# SP6 Round-30 Fix Notes (`sp6_parallel_work`)

Responses and 3-part review notes (`1. Invariant`, `2. Sibling Sweep`, `3. Lens Table`) closing the Round-29/30 findings across Codex CLI (`codex-review-r29-{a,b1,b2,c,d}.md`: `38` findings = `12` P1 + `26` P2) and `Round-30 SP6 Independent Reviewer` (`693...`/`6e63b767` against `70bad3ca0f0167c2e1ccef097cc5c1f04bb619ee`: `3` findings, `1a`–`1c` in Finding 1; total `41` items across both channels, noting `C-P2-4`, `D-P2-3`, and 5 Round-31 residual P2 items were subsequently closed/re-verified in [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md)), committed cleanly as:
- **Commit R30-1** (`412e9180aa4516c32eb25dbaa669caf3b7791e5f`, `src/` + `tests/` ONLY; `33` files changed, `2058+` / `655-`)
- **Commit R30-2** (`30e2243e1894f34a4084a08016bc44602c6d7088`, `docs/` ONLY; zero `src/` or `tests/` changes beyond `412e9180`)

## Round-31 Errata (Superseding Misstatements Audited at `30e2243e`)

1. **Finding Count Arithmetic (Index Header above & Ledger):** `codex-review-r29-{a,b1,b2,c,d}.md` totaled `38` findings (`12` P1 + `26` P2) plus `3` findings in `6e63b767` (`41` combined across both sources, not `41` Codex CLI findings). Note index rows below grouped `C-P2-1..C-P2-5` and `D-P2-1..D-P2-5`; `C-P2-4` and `D-P2-3` oracle isolation gaps were completed in Round 31 (`round31_cd.py`).
2. **Stream A `event_seq` & Oracle/Test Claims (`L15, L69-71, L87`):** `SkillReadAckRecord` / `SkillPatchEventRecord` ([`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py#L207-L279)) enforce `require_positive_int` (`event_seq >= 1`), NOT `>= 0` as written in `L77` (superseded; `event_seq=0` fails on record construction). In `30e2243e:tests/domain/test_sp6_metrics_oracle.py`, `if len(causal_ids) >= 2:` was dead against the single causal lesson in `jev_cost_approvals_durability.json`, and `round30_ab.py` (`L146-L190`, plus explicit `null` at `L128-L143`) exercised `event_seq` while `probe_r30_red_green.py` `P07`/`P08` tested `local_files`/`peeking`; all `13` audit keys, all `10` columns of `METRIC_DICTIONARY`, Sample A/B/C JSON parity, and isolated causal downgrades were closed across Round 31–32 (`test_sp6_metrics_oracle.py`, `round31_ab.py`, `round32_ab.py`).
3. **Stream B `_stats.py`, Peeking Ratio & Disjoint-Delivery Test (`L130, L144, L152`):** At `412e9180`, `_stats.py` called `NormalDist().inv_cdf(1.0 - alpha / 2.0)` without `hi=100.0`, which raised `StatisticsError` for `alpha <= 1.11e-16`; Round 31 replaced this with `-NormalDist().inv_cdf(alpha / 2.0)` plus asymptotic Newton (and Round 32 switched below `2 * sys.float_info.min` + rational `evaluate_peeking_alpha` in [`_stats.py`](../../src/superbrain/domain/measurement/holdout/_stats.py#L28-L99)), added disjoint-Delivery `task_policy_sigs` tests (`B1-P1-2` / `B2-P2-1`), and added single-gate isolated `causal_gates` twins (`B1-P2-4` / `B2-P2-8`) across `round31_ab.py`, `round32_ab.py`, and `test_sp6_holdout_oracle.py`.
4. **Stream C `merge_export_intents_on_restore`, HWM Coverage & `pre_emit_state_fn` (`L20, L188, L191, L216, L222`):** `merge_export_intents_on_restore` resides in [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L156-L172) (not `_reconcile.py`). HWM coverage includes `EXPORTED`, `UNEMITTED_WITHDRAWN`, and retained `MAYBE_EXPORTED` slots ([`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L342-L416)). `pre_emit_state_fn` became **mandatory** whenever `emit_fn is not None` in Round 31 ([`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L332-L391)).
5. **Stream D `matches_approval_message` & `C<->D` Oracle (`L282, L312, L324`):** `matches_approval_message` checks `approval.subject_id == record.subject_id` (not `challenge.subject_id`) alongside `challenge.nonce` and `challenge.expires_at`. `round30_cd.py` `L428-495` combined multi-field Phase-2 diffs and kernel-coupled `(action, recovery_scope)`; isolated Phase-2, uncoupled `APPROVE`, and `STATIC` `recovery_scope` matrices live in `round31_cd.py` (Round 31).

## Complete Round-29/30 Finding-to-Section & Witness Index

| Reviewer & ID | Topic Summary | Section Below | Primary Code / Doc Witness | Mutation / Gate Proof |
| --- | --- | --- | --- | --- |
| `A-P1-1` | `red_local` blocks local fallback on nominated skill | `R30-A-1` | [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py#L190-L343) | `R30_A1`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L91-L111) |
| `A-P1-2` | Pre-dedup validation of `LessonBenefitInput` | `R30-A-1` | [`metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L278) | `R30_A2`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L112-L128) |
| `A-P1-3` | Explicit JSON `null` rejected in `_en` (`sp6_report.py`) | `R30-A-1` | [`sp6_report.py`](../../src/superbrain/application/sp6_report.py#L86-L95) | `R30_A3`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L129-L146) |
| `A-P2-1` | `event_seq` ordering (`ack.event_seq < patch.event_seq`) | `R30-A-2` | [`_funnel_helpers.py`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L85-L124), [`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py#L207-L279) | `R30_A4`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L147-L193) |
| `A-P2-2`, `A-P2-3` | Parity wording (`METRIC_DICTIONARY`), `13` audit fields, isolated causal downgrade | `R30-A-2` | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md#L28-L35), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py#L252-L260) | [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L147-L193), `152 passed` |
| `B2-P1-1` | Persistent Option (i) `focal_strategy` & `mixed_focal_strategies` | `R30-B-1` | [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py#L313-L429), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L175-L322) | `R30_B1`, `R30_B2`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L194-L248) |
| `B1-P1-1`, `B2-P1-2`, `B1-P1-2` | Task anomaly isolation (`!is_inact and WORK`) & cross-Delivery `task_policy_sigs` | `R30-B-1` | [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491) | `R30_B3`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L249-L288) |
| `B1-P1-3`, `B1-P2-3` | `sequential_adjusted_alpha` required & drives decisions; 95% `itt.ci_95` (`_stats.py`) | `R30-B-2` | [`_stats.py`](../../src/superbrain/domain/measurement/holdout/_stats.py#L10-L79), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L325-L355) | `R30_B4`, `R30_B5`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L289-L322) |
| `B1-P2-1`..`B2-P2-5` | Option (ii) denom/`WORK` key/`(0,1)`, strict `delivery_sequence`, fail-closed inputs, oracle/doc parity | `R30-B-3` | [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py#L86-L207), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430) | `R30_B6`, `R30_B7`, [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L323-L382) |
| `C-P1-1` | Warm restore merges live `export_intents`; HWM covers `EXPORTED`, `UNEMITTED_WITHDRAWN`, & `MAYBE_EXPORTED` | `R30-C-1` | [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L395-L499), [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L156-L172) | `R30_C1`, [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L107-L167) |
| `C-P1-2`, `6e63b767` `1a` | `MappingProxyType` freeze, `pre_emit_state_fn`, upfront `callable(...)` & `bytes` checks | `R30-C-2` | [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L16-L172), [`_publish_verify.py`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L240-L309) | `R30_C2`, [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L168-L218) |
| `C-P2-1`..`C-P2-5`, `6e63b767` `1b`/`1c` | Batch tokens dest scrub, aware `expires_at`, strict `int` schema, `_schema`/dataclass/leak guards, non-empty `resources` | `R30-C-3` | [`_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py#L183-L205), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L305-L461) | `R30_C3`..`R30_C5`, [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L219-L332) |
| `D-P1-1`, `D-P1-2` | Phase-2 `require_challenge_match=True`; `< 1024` grants before nonce burn | `R30-D-1` | [`proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L248-L343), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L127-L173) | `R30_D1`, `R30_D2`, [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L333-L391) |
| `D-P2-1`..`D-P2-5` | Upfront `ApprovalChannel` type, pre-traversal caps, `C<->D` field isolation, matrix/`_MAX_TARGETS=1024`/head docs | `R30-D-2` | [`proposal_gen/generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L119-L141), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L184-L299) | `R30_D3`, `R30_D4`, [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L392-L495) |
| `A/B1/B2/C/D P2-5`, `6e63b767` `2`/`3` | Anchor sweep (`round20..29`), ledger `§1.4` & 1-to-1 SHAs, LF all docs, `<795KB` bundle manifest | `R30-DOC-1` | [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md#L132-L148), `check_docs_portability.py` | `c2-r30-gates.txt`, `codex-r30-bundle-manifest.txt` |

*(Non-weakening schema-sync disclosure: [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L51-L61) added optional `focal_strategy: ho.FocalSelectionStrategy | None = None` on `_obs(...)`, and lines `368-386` tag Option (i) `WORK` rows `h_false`, `h_true`, and `clean_pair` with `FocalSelectionStrategy.TOP_RANK_DETERMINISTIC` to match the `base_h = simulate_trial_observations(...)` default policy so `R20` mixed/clean holdout leakage fixtures isolate delivery contamination rather than failing intentionally on `mixed_focal_strategies`.)*

---

## Stream A Findings (`codex-review-r29-a`: `3 P1`, `5 P2`)

### `R30-A-1`: `red_local` Block on Local Fallback, Pre-Dedup `LessonBenefitInput` Validation, and Explicit JSON `null` Rejection (`A-P1-1`, `A-P1-2`, `A-P1-3`)

#### 1. Invariant
Metrics attribution must block local fallback whenever the skill is redacted for local context even if another Delivery nominated it, every `LessonBenefitInput` item must be type- and invariant-checked before `dedup_by_key` can drop a duplicate tuple, and defaulted enum JSON fields must reject explicit `null` with `BrainError(ErrorCode.INVALID_INPUT)` while keeping missing fields defaulted to legacy semantics.

#### 2. Sibling Sweep
Checked [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py#L190-L343), [`metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L278), [`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py#L404-L432), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py#L71-L112), [`_funnel_helpers.py`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L45-L76), and [`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L91-L146):
- In `calculator.py` (`compute_funnel` `L297-L314`), moved `red_local` evaluation outside `if not ok_deliv:` so explicit `obs.delivery_id is None` / receipt-less fallback checks `not red_local` before crediting `explicit_reads` / `unattributed_local_digest_match_count` even when a distinct Delivery in the same `work_ctx` nominated the skill (`R30_A1`).
- In `metrics/__init__.py` (`_compute_lessons` `L252-L265`), validated `isinstance(lessons, Sequence)` (excluding `str`/`bytes`/`bytearray`/`memoryview`) and executed `if not isinstance(item, LessonBenefitInput): ... item.__post_init__()` on **every** input element ahead of `dedup_by_key`, covering all `(bool/float/non-finite/contradictory-gate)` permutations regardless of duplicate tuple ordering (`R30_A2`).
- In `sp6_report.py` (`_en` `L86-L95`), separated `if key not in obj and default is not None: return default` from `val = obj.get(key)` so explicit `"observation_completeness": null` raises `BrainError(ErrorCode.INVALID_INPUT)` on both `success` and `failure` outcomes (`R30_A3`) while preserving omitted legacy defaults.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Local-fallback and passive capture classification are pure synchronous deterministic transforms. |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple `SkillRef` keys isolate epochs before funnel and lesson computations. |
| 3. Old binaries, old data, version fences | fixed here | `_en` distinguishes missing optional key from explicit JSON `null` (`R30_A3`). |
| 4. Every path to the same invariant | fixed here | Pre-dedup `LessonBenefitInput` validation catches invalid entries in both domain `_compute_lessons` and `sp6_report.py` (`R30_A2`). |
| 5. Concurrency, shutdown and cutoffs | holds | `calculator.py` (`485L`), `metrics/__init__.py` (`406L`), and `sp6_report.py` (`499L`) remain `<= 500` lines. |
| 6. Authority, identity and scope | fixed here | Delivery nomination exemption no longer bypasses `red_local` local-redaction isolation (`R30_A1`). |
| 7. Fail closed at limits and on the unknown | fixed here | `observation_completeness: null` and bypassed `quality_gates_passed=1`/`0`/`control_n=True` fail closed (`BrainError`). |
| 8. What actually left, and to whom | fixed here | Redacted local skills increment `unattributed_local_digest_match_count` only when `not red_local`. |
| 9. The world outside the daemon | holds | Pure metric/DTO boundaries without direct filesystem reads. |
| 10. Evidence and oracles | fixed here | Proven RED on `70bad3ca:src` (`P01..P03`), GREEN in `round30_ab.py` (`L91-L146`), and killed by `R30_A1`, `R30_A2`, `R30_A3`. |
| 11. The document agrees with itself | fixed here | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md#L826-L832) reflects `not red_local`, pre-dedup checks, and explicit `null` rejection. |

---

### `R30-A-2`: `event_seq` Patch/ReadAck Ordering, Parity Scope Precision, and Isolated Causal Twins (`A-P2-1`, `A-P2-2`, `A-P2-3`)

#### 1. Invariant
Causal patch attribution metrics (`patches_after_read_ack`) must enforce strict `ack.event_seq < patch.event_seq` ordering whenever `event_seq` is present, metrics design/ledger parity statements must describe the exact asserted key/row scope, and causal-downgrade regression tests must vary the single tested gate while matching sibling cohort counts and outcomes.

#### 2. Sibling Sweep
Checked [`SkillReadAckRecord`](../../src/superbrain/domain/measurement/metrics/models.py#L207-L222), [`SkillPatchEventRecord`](../../src/superbrain/domain/measurement/metrics/models.py#L262-L279), [`patch_allowed_and_acked`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L84-L123), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py#L149-L247), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py#L252-L260), [`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L147-L193), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md#L28-L35), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md#L288):
- Added optional `event_seq: int | None = None` (validated `type is int and >= 0` when provided, keeping omitted legacy compatibility) to `SkillReadAckRecord` (`L207-L222`) and `SkillPatchEventRecord` (`L262-L279`), parsed strictly via `_oi` in `sp6_report.py`.
- Updated `patch_allowed_and_acked` (`L85-L124` at `7aef0291`; `L79-L118` in `412e9180`) to track `(task_id, principal_id) -> list[int | None]` `event_seq` values and require `any(s is not None and s < p_ev.event_seq for s in seqs)` whenever `p_ev.event_seq is not None` and ACK `event_seq`s exist (`R30_A4`), rejecting pre-ACK (`patch.event_seq <= ack.event_seq`), `event_seq=0`, and same-seq patches while keeping principal/nomination isolation intact.
- Strengthened `test_sp6_metrics_oracle.py` (`L252-L260` single-lesson `control_n=29` isolated downgrade check without perturbing sibling `nhân quả` lessons) and `test_sp6_review_round30_ab.py` (`L147-L193` asserting all `13` `FunnelAuditCounts` keys, all `25` `METRIC_DICTIONARY` rows, isolated `WORK`+`PARTIAL` conflict/missing causal pairs, and pre-ACK vs post-ACK twins).
- Corrected [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md#L30) (`L30`, `L833`) from `"verbatim"` overclaim to the exact verified summary scope (`metric_id`s, ordering, categories, claim labels, and verified filter/coverage fields).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Retry ACK/patch events with distinct or equal `event_seq` evaluate deterministically regardless of input order. |
| 2. Restore, rollback and migration rewind state | holds | Optional `event_seq` defaults cleanly to `None` on legacy pre-sequence records. |
| 3. Old binaries, old data, version fences | fixed here | Rejects `bool`, negative `int`, or `str` on `event_seq`; preserves legacy `None` compatibility. |
| 4. Every path to the same invariant | fixed here | Both `SkillReadAckRecord`/`SkillPatchEventRecord` constructors and `sp6_report.parse_metrics_input` validate `event_seq`. |
| 5. Concurrency, shutdown and cutoffs | holds | Chronological `ack.event_seq < patch.event_seq` holds identically under permutation of input lists. |
| 6. Authority, identity and scope | fixed here | Principal-bound `(task_id, principal_id)` ACK check now composes with strict `ack.event_seq < patch.event_seq` causal order. |
| 7. Fail closed at limits and on the unknown | fixed here | Equal/earlier patch sequences (`patch.event_seq <= ack.event_seq`) fail to earn `patches_after_read_ack` credit. |
| 8. What actually left, and to whom | holds | Only verified post-ACK patches under matching work context & principal count toward post-use patch rate. |
| 9. The world outside the daemon | holds | Event sequences align with host telemetry adapters documented in handover ledger `§5.1`. |
| 10. Evidence and oracles | fixed here | `R30_A4` killed (`0.29s`), `test_sp6_metrics_oracle.py` + `round30_ab.py` assert all `13` audit fields & `25` dictionary entries. |
| 11. The document agrees with itself | fixed here | `sp6-metrics-report-oracle.md` (`L30`, `L833`) and `sp6-handover-ledger.md` (`L288`) match exact asserted scope. |

---

## Stream B Findings (`codex-review-r29-b1` & `codex-review-r29-b2`: `5 P1`, `11 P2`)

### `R30-B-1`: Option (i) `focal_strategy` Cohort Identity, Task-Anomaly Isolation, and Cross-Delivery Policy Consistency (`B2-P1-1`, `B1-P1-1`, `B2-P1-2`, `B1-P1-2`)

#### 1. Invariant
Every Option (i) `WORK` holdout record and observation must persist its `FocalSelectionStrategy` so heterogeneous focal-selection cohorts (or mixtures of legacy `None` and tagged Option (i) rows) fail closed with `mixed_focal_strategies`, task-level assignment violations (`mixed_task_policy_modes`, `inconsistent_task_assignment`, `option_i_multiple_lessons_in_task`) must exclude inactive rows and invalidate only participating lessons without poisoning unrelated clean cohorts, and task-level audit must detect `(policy_mode, policy_version, seed, focal_strategy)` drift across disjoint Deliveries on the same `task_id`.

#### 2. Sibling Sweep
Checked [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py#L313-L429), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py#L220-L329), [`validate_focal_strategy`](../../src/superbrain/domain/measurement/holdout/_validate.py#L226-L231), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L48-L286), [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L368-L386), and [`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L194-L288):
- Added `focal_strategy: FocalSelectionStrategy | None = None` on `DeliveryHoldoutRecord` and `HoldoutTrialObservation` (enforced via `validate_focal_strategy` `L162-L167`: required for Option (i) `WORK`, forbidden `None` otherwise; parsed strictly in `parse_holdout_observation`, rejecting missing `focal_strategy` when `allow_legacy_omitted=False` and `mode==OPTION_I_FOCAL_PER_TASK & WORK`, `R30_B2`).
- Added `len({t.focal_strategy for t in trials}) > 1` -> `"mixed_focal_strategies"` inside `_evaluate_lesson_preliminary` (`L173-L200`, `R30_B1`), failing closed on strategy mixing including legacy `None` + tagged Option (i) rows, and updated `normalize_task_trial` + `audit_batch_delivery_consistency` envelopes to key on `focal_strategy`.
- Updated `evaluate_holdout_batch` (`L397-L445`) so `task_modes`, `task_policy_sigs` `(policy_mode, policy_version, seed, focal_strategy)`, `opt1_denom_refs`, and `opt1_held_refs` skip inactive (`is_inact`) and `DISCOVER` rows, record violations into `all_batch_violations` AND scope `lesson_extra_viols` exclusively to participating `ref`s on that task (`R30_B3`), while detecting disjoint-Delivery policy drift (`v1` vs `v2` / distinct seeds / distinct `focal_strategy`) across Deliveries on the same `task_id`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Retries replay exact `focal_strategy`; cross-Delivery drift catches mid-task policy changes on restart. |
| 2. Restore, rollback and migration rewind state | holds | Legacy `allow_legacy_omitted=True` remains supported on isolated historical cohorts without silently pooling with new cohorts. |
| 3. Old binaries, old data, version fences | fixed here | Disjoint Deliveries mixing `policy_version`, `seed`, or `focal_strategy` on one `task_id` fail closed (`inconsistent_task_assignment`). |
| 4. Every path to the same invariant | fixed here | `HoldoutSimulator`, `DeliveryHoldoutRecord`, `HoldoutTrialObservation`, `normalize_task_trial`, `audit_batch_delivery_consistency`, and `evaluate_holdout_batch` enforce identical `focal_strategy` & task-anomaly scoping (`R30_B1..B3`). |
| 5. Concurrency, shutdown and cutoffs | holds | Permutation-invariant sort key includes `focal_strategy`; `evaluator.py` stays `496L <= 500` lines. |
| 6. Authority, identity and scope | fixed here | Disjoint Option (i) cohorts using `top_rank_deterministic` vs `uniform_eligible` under shared `sp6-cmp-opt1` prefix fail closed (`B2-P1-1`). |
| 7. Fail closed at limits and on the unknown | fixed here | Inactive/malformed rows in another task/lesson never poison unrelated causal cohorts (`B1-P1-1`, `B2-P1-2`). |
| 8. What actually left, and to whom | holds | Non-focal `SHOW` exclusions stay excluded from randomized ITT denominators regardless of focal strategy. |
| 9. The world outside the daemon | not applicable | Pure domain evaluation. |
| 10. Evidence and oracles | fixed here | Proven RED on `70bad3ca:src` (`P05..P07`), killed by `R30_B1..B3` (`round30_ab.py` `L194-L288`), and `round20_ab.py` (`L368-L386`) schema-synced without weakening. |
| 11. The document agrees with itself | fixed here | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md#L18-L58) matches `focal_strategy` persistence and task-scoped anomaly handling. |

---

### `R30-B-2`: `sequential_adjusted_alpha` Decision Calibration and Fixed 95% Reporting CI Extraction (`B1-P1-3`, `B1-P2-3`)

#### 1. Invariant
When extra looks (`peek_count > allowed_peeks`) spend alpha via `sequential_alpha_spent=True` without `allow_uncorrected_peeking`, `PeekingContext` must supply a validated strictly interior `sequential_adjusted_alpha < gate_config.alpha`, which must govern final significance/BH causal & dormant decisions while keeping `itt.ci_95` strictly calibrated as a fixed 95% Newcombe-Wilson reporting interval.

#### 2. Sibling Sweep
Checked [`_stats.py`](../../src/superbrain/domain/measurement/holdout/_stats.py#L1-L65), [`PeekingContext`](../../src/superbrain/domain/measurement/holdout/models.py#L435-L461), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L250-L350), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py#L141-L186), and [`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L289-L322):
- Extracted statistical helpers (`normal_z_for_alpha` with extended search bound `hi=100.0` so small alphas don't saturate at `z=10`, `newcombe_diff_ci`, `two_proportion_p_value`, `srm_chi2_p_value`, `benjamini_hochberg`) into [`_stats.py`](../../src/superbrain/domain/measurement/holdout/_stats.py#L1-L65) (`65L`, keeping `evaluator.py` `496L <= 500` lines).
- Added `sequential_adjusted_alpha: float | None = None` on `PeekingContext` (`L432-L456`), requiring `sequential_adjusted_alpha is not None` and finite `(0, 1)` when `peek_count > allowed_peeks and sequential_alpha_spent` (`R30_B4`), and rejecting `sequential_adjusted_alpha >= g.alpha` inside `_evaluate_lesson_preliminary`.
- Separated reporting CI (`z_95 = normal_z_for_alpha(0.05)` -> `itt.ci_95_low/ci_95_high`) from decision CI (`eff_alpha = sequential_adjusted_alpha ... else g.alpha` -> `(dec_ci_lo, dec_ci_hi)` passed into `_finalize_lesson_eval` `L320-L350` defaulting safely when `None`, `R30_B5`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Evaluation remains pure and stateless across re-evaluations of the same look. |
| 2. Restore, rollback and migration rewind state | holds | Optional `sequential_adjusted_alpha=None` remains backward-compatible when `peek_count <= allowed_peeks`. |
| 3. Old binaries, old data, version fences | fixed here | Rejects bare boolean `sequential_alpha_spent=True` without calibrated `sequential_adjusted_alpha`. |
| 4. Every path to the same invariant | fixed here | Both BH `adj_p <= eff_alpha` and benefit/harm decision CIs use `eff_alpha` while `ci_95` reports 95% (`R30_B5`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | `stopped_early_on_significance=True` fails `peeking_discipline` unconditionally even when `sequential_adjusted_alpha` is supplied. |
| 6. Authority, identity and scope | holds | Explicit `allow_uncorrected_peeking=True` bypasses peeking gate only as an explicit policy choice. |
| 7. Fail closed at limits and on the unknown | fixed here | `sequential_adjusted_alpha >= g.alpha`, non-finite floats, or values outside `(0, 1)` fail closed (`R30_B4`); `hi=100.0` avoids `z=10` saturation. |
| 8. What actually left, and to whom | holds | Borderline results fail to promote causal claims when adjusted threshold is stricter than nominal `0.05`. |
| 9. The world outside the daemon | not applicable | Pure statistical kernel. |
| 10. Evidence and oracles | fixed here | Proven RED (`P08`), verified by [`round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L289-L322), and killed by `R30_B4`, `R30_B5`. |
| 11. The document agrees with itself | fixed here | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md#L57-L59) clarifies fixed 95% reporting CI vs `sequential_adjusted_alpha` decision bar. |

---

### `R30-B-3`: Durable Delivery Contract Parity, Strict `delivery_sequence`, Fail-Closed Batch Inputs, and Holdout Oracle/Design Sync (`B1-P2-1`, `B1-P2-2`, `B1-P2-4`, `B1-P2-5`, `B2-P2-1`..`B2-P2-6`)

#### 1. Invariant
Durable `DeliveryHoldoutRecord` validation must match `DeliveryRequest` & evaluator invariants (`WORK` `idempotency_key`, forbidden `DISCOVER` key, Option (ii) `SHOW` requiring `in_denominator=True`, strict interior `(0, 1)` propensities), strict parsing (`allow_legacy_omitted=False`) must reject omitted `delivery_sequence` cleanly while legacy `to_dict()` strips `None` optional fields, `evaluate_holdout_batch` and `parse_holdout_observation` must fail closed with `BrainError` on invalid container/config/mixed-key inputs, and holdout oracle tests and design docs must agree on exact versions, failure sets, Manski harm bounds, and leakage denominators.

#### 2. Sibling Sweep
Checked [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py#L86-L207), [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py#L272-L429), [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py#L139-L150), [`test_sp6_holdout_oracle.py` (`ev_mut`)](../../tests/domain/test_sp6_holdout_oracle.py#L334-L340), [`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py#L323-L382), and [`sp6-holdout-design.md`](../design/sp6-holdout-design.md#L50-L118):
- Enforced inside `_validate.py` (`validate_candidate_arm_invariants` & `validate_delivery_envelope`): Option (ii) active eligible `SHOW` requires `in_denominator=True` (`R30_B6`), `WORK` requires non-empty `idempotency_key`, `DISCOVER` forbids `idempotency_key`, and randomized arms require strictly interior `(0, 1)` propensities with representable `1.0 - p != 1.0`.
- Enforced inside `_classify.parse_holdout_observation` (`L349-L427`): `if not allow_legacy_omitted and "delivery_sequence" not in raw: raise BrainError(...)` (`R30_B7`), rejected mixed-type unknown keys without `sorted(unknown)` `TypeError`, and updated `HoldoutTrialObservation` / `DeliveryHoldoutRecord` serialization (`_validate.dataclass_to_dict` omitting `None` optional fields on `focal_strategy`/`delivery_sequence`/`lifecycle_state`) for clean legacy round-trip.
- Enforced upfront inside `evaluate_holdout_batch` (`L353-L380`): `Sequence` (excluding `str`/`bytes`/`bytearray`/`memoryview`), strict `QualityGateConfig`, `PeekingContext`, and `DeploymentMode` validation ahead of `all(...)` / iteration (`round30_ab.py` `L361-L382`).
- Fixed `test_sp6_holdout_oracle.py`: per-candidate check (`L139-L150`) now uses exact `pv = f"{prefix}-{sfx}"` matching `build_option_comparison_report` (asserting `a.policy_version == pv`) and `L334-L340` asserts exact equality `set(ev_mut.failed_gate_codes) == {"holdout_contamination", "pipeline_assignment_invalid"}`.
- Fixed `sp6-holdout-design.md` (`L55` `manski_worst_case_high >= -harm_margin`, `L111` `EXCLUDED_ALWAYS_SHOW`/`NOT_ELIGIBLE_SKILL` retained buckets vs `INELIGIBLE_INACTIVE`/non-`ACTIVE` randomized, `L115` raw `HOLDOUT | mixed_leak` denominator).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Legacy `to_dict()` omits `None` fields cleanly so re-parsing succeeds under `allow_legacy_omitted=True`. |
| 2. Restore, rollback and migration rewind state | fixed here | Strict vs legacy modes cleanly separate versioned observations from pre-sequence legacy rows (`R30_B7`). |
| 3. Old binaries, old data, version fences | fixed here | Strict parser rejects omitted `delivery_sequence`, `focal_strategy` (`Option (i) WORK`), and `lifecycle_state`. |
| 4. Every path to the same invariant | fixed here | `DeliveryRequest`, `DeliveryHoldoutRecord`, `CandidateAssignment`, and `evaluate_holdout_batch` enforce identical Option (ii)/key/propensity contracts (`R30_B6`). |
| 5. Concurrency, shutdown and cutoffs | holds | Single-pass `Sequence` check avoids generator exhaustion inside `evaluate_holdout_batch`. |
| 6. Authority, identity and scope | holds | `WORK` non-empty `idempotency_key` & `DISCOVER` empty key enforced on durable records too. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects `None`, scalars, `bytearray`, generators, falsy wrong config types, and `{1: 2}` unknown-key mappings with `BrainError`. |
| 8. What actually left, and to whom | holds | Raw `HOLDOUT` + mixed-leak union denominator documented and verified accurately in [`sp6-holdout-design.md`](../design/sp6-holdout-design.md#L115). |
| 9. The world outside the daemon | not applicable | Pure domain validation & test alignment. |
| 10. Evidence and oracles | fixed here | `test_sp6_holdout_oracle.py` (`L139-L150`, `L334-L340`) & `round30_ab.py` (`L323-L382`) verify all checks; `R30_B6`, `R30_B7` killed. |
| 11. The document agrees with itself | fixed here | `sp6-holdout-design.md` `L55`, `L111`, `L115`, and `§1` agree verbatim with `evaluator.py` & `_classify.py`. |

---

## Stream C & Subagent `6e63b767` Findings (`codex-review-r29-c` `2 P1, 5 P2` + `6e63b767` Finding `1` Defects `1a`–`1c`)

### `R30-C-1`: Warm-Restore Preservation of Live `export_intents` & `EXPORTED`-Only HWM Advancement (`C-P1-1`)

#### 1. Invariant
Policy-store warm restore (`restore_policy_store`) must preserve and monotonically merge known `live_policy.export_intents` alongside backup intents (preventing a post-backup export from being dropped or rewritten as `UNEMITTED_WITHDRAWN`), and `reconcile_policy_exports` must require live `EXPORTED` proof for a sequence before advancing `export_sequence_hwm`.

#### 2. Sibling Sweep
Checked [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L395-L499), [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280), [`collect_manifest_reconciliation`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L342-L416), and [`test_sp6_review_round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L107-L167):
- Extracted monotonic `merge_export_intents_on_restore(live_intents, backup_intents)` (`L49-L97`) and invoked it in `restore_policy_store` (`revocation.py` `L413-L416`, `R30_C1`) whenever `live_policy is not None`: preserves `EXPORTED` intents over stale backup entries, upgrades `MAYBE_EXPORTED`/`UNEMITTED_WITHDRAWN` cleanly without losing live provenance or resource mappings, and rejects conflicting `bundle_sequence`/`export_id` collisions fail closed with `INTEGRITY_FAILURE`.
- Hardened `reconcile_policy_exports` (`revocation.py` `L442-L498`) + `collect_manifest_reconciliation` so live `EXPORTED` evidence is verified across retained/reconstructed slots when advancing HWM and later `quarantine_digest` / `find_affected_public_ids_for_resource` lookups preserve full source-to-public mappings across restore orders and repeated restores (`L107-L167`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | `MAYBE_EXPORTED` and `EXPORTED` live intents survive warm restore without resetting sequence proofs. |
| 2. Restore, rollback and migration rewind state | fixed here | Both restore orders (`live > backup`, repeated restore, warm/cold) retain live export closures and resource quarantine lookups (`R30_C1`). |
| 3. Old binaries, old data, version fences | holds | Schema `v2` checks run ahead of merge; backup intents remain validated. |
| 4. Every path to the same invariant | fixed here | `merge_export_intents_on_restore` enforces uniform `validate_retained_intent_skills` across live and backup intent maps. |
| 5. Concurrency, shutdown and cutoffs | holds | Monotonic `export_sequence_hwm` and `security_epoch` never drop below live/lock watermarks. |
| 6. Authority, identity and scope | holds | Conflicting `bundle_sequence` or `export_id` values between live and backup raise `ErrorCode.INTEGRITY_FAILURE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing live export proof blocks declaring a previously exported sequence `UNEMITTED_WITHDRAWN`. |
| 8. What actually left, and to whom | fixed here | Derived `compute_required_revocations` & `find_affected_public_ids_for_resource` remain complete after post-backup exports + warm restore. |
| 9. The world outside the daemon | holds | Post-restore quarantine cleanly flags previously exported public IDs. |
| 10. Evidence and oracles | fixed here | Killed by `R30_C1` (`0.62s`), verified in [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L107-L167) across repeated restores & quarantine. |
| 11. The document agrees with itself | fixed here | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md#L110-L166) documents `merge_export_intents_on_restore` & `EXPORTED` HWM rules. |

---

### `R30-C-2`: Immutable Snapshot Proxy Freezing, Post-Commit / Pre-Emit State Re-Verification, and Upfront Callable/Bytes Contracts (`C-P1-2`, `6e63b767` Defect `1a`)

#### 1. Invariant
Public-bundle `PolicyBundleState` and `MainStoreSkillSnapshot` collections must freeze mutable dicts via `MappingProxyType` so callbacks cannot silently mutate in-flight snapshots, `publish_approved_bundle` and `publish_public_bundle_checked` must support `pre_emit_state_fn` post-commit/pre-emit live re-verification (`intent_committed_unemitted` with zero `emit_fn` calls on revoked/drifted state), and all hook and custom-filter callables and outputs must be validated upfront before intent persistence or `.decode()`.

#### 2. Sibling Sweep
Checked [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L16-L172), [`_publish_verify.py`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L22-L332), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L332-L391), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L83-L157), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L244-L329), [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py#L348-L391), and [`test_sp6_review_round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L168-L218):
- Extracted `_guards.py` (`140L`: `freeze_mapping`, `require_callable`, `require_optional_callable`, etc.) and `_publish_verify.py` (`282L`: keeping `exporter.py` `377L <= 500` lines).
- Frozen `PolicyBundleState` (`repo_policies`, `export_intents`, all 4 `revoked_*` maps) and `MainStoreSkillSnapshot` (`skills`, `blob_bytes`) via `freeze_mapping` (`MappingProxyType`) in `__post_init__` so direct mutation inside callbacks raises `TypeError` deterministically.
- Added optional `pre_emit_state_fn` to `publish_approved_bundle` and `publish_public_bundle_checked` (`_publish_verify.verify_post_commit_dispatch` `L240-L282`, `R30_C2`), re-checking live policy (`o1_policy`, `repo_policies` egress, revocations/quarantines, distribution rights, CAS bytes) AFTER `on_intent_committed` and BEFORE `emit_fn` (`intent_committed_unemitted`, `completed=False`, `emit_fn` trace `== 0`).
- Validated `require_callable`/`require_optional_callable` upfront for `emit_fn`, `on_intent_committed`, `on_export_completed`, `archive_check_fn`, `filter_fn`, and `pre_emit_state_fn` across direct and facade paths, plus `type(f_bytes) is not bytes` in `match_known_export_records` (`L267`) and `test_cd_r19_p1_3` missing-`on_intent_committed` (`POLICY_UNAVAILABLE`) preservation.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Non-callable `emit_fn`/`on_intent_committed`/`on_export_completed`/`pre_emit_state_fn` fail `BrainError(INVALID_INPUT)` BEFORE `on_intent_committed` runs; `pre_emit_state_fn` rejection yields `intent_committed_unemitted` with committed `export_id` intact. |
| 2. Restore, rollback and migration rewind state | holds | Post-commit/pre-emit rejections preserve durable `MAYBE_EXPORTED` intents for clean reconciliation. |
| 3. Old binaries, old data, version fences | holds | Re-verification checks live `o1_policy` & `schema_version == 2` before dispatch. |
| 4. Every path to the same invariant | fixed here | Direct `publish_approved_bundle`, facade `publish_public_bundle_checked`, `stage_public_bundle_for_approval`, and `match_known_export_records` enforce identical callable & `bytes` checks. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `freeze_mapping` (`MappingProxyType`) closes shared-dict TOCTOU mutation; splitting `_guards.py`/`_publish_verify.py` keeps all `.py` `<= 500L`. |
| 6. Authority, identity and scope | fixed here | Mid-flight revocation, repo egress disabling, rights withdrawal, `O1` change, or CAS tamper between intent commit and emit blocks dispatch (`R30_C2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`bytes` custom filter output raises `BrainError(INVALID_INPUT)` instead of `AttributeError: 'str' object has no attribute 'decode'`. |
| 8. What actually left, and to whom | fixed here | Zero `emit_fn` invocations when `pre_emit_state_fn` detects policy/rights/CAS drift or when hooks are non-callable. |
| 9. The world outside the daemon | fixed here | External registry remains clean (`0` emitted archives) across every mid-publish drift or CAS tampering twin. |
| 10. Evidence and oracles | fixed here | `round30_cd.py` (`L168-L218`, `L250-L279`) & `R30_C2` kill (`0.39s`) verify freeze, `pre_emit_state_fn`, callable checks, and legacy compatibility. |
| 11. The document agrees with itself | fixed here | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md#L106-L167) documents `MappingProxyType`, `pre_emit_state_fn`, and upfront callability. |

---

### `R30-C-3`: Batch Dest Scrubbing, Aware `expires_at`, Strict `int` Schema, Non-Empty `resources`, Sibling Guards (`6e63b767` `1b`/`1c`), and Stream C Oracle Parity (`C-P2-1`..`C-P2-5`)

#### 1. Invariant
Rejected destinations must scrub batch candidate forbidden tokens on all paths, `verify_pre_publish` and reconciliation approval validation must reject naive `expires_at` (`require_aware_datetime`), schema version fences must reject `bool`/`float` (`type(v) is int`), all privacy/leak/schema/nested-dataclass/reconcile entry points (`6e63b767` Defects `1b`–`1c`) must fail closed with `BrainError`, `PublicManifestSkillEntry` and `ExportedSkillRecord` must forbid empty resource tuples uniformly across commit, migration, and completion, and Stream C oracle tests and docs must verify exact fixture flags and twin claims.

#### 2. Sibling Sweep
Checked [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L40-L172), [`_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py#L183-L205), [`_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py#L85-L100), [`assert_archive_privacy_clean`](../../src/superbrain/application/_sp6_bundle_privacy.py#L368-L388), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L148-L203), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L40-L133), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L250-L494), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L51-L216), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L77-L340), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L107-L329), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py#L161-L190), and [`test_sp6_review_round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L219-L332):
- Passed `cand_tokens` (`collect_candidates_forbidden_tokens`) into `safe_rejected_destination` across `stage_public_bundle_for_approval` and `publish_public_bundle_checked` (`sp6_public_bundle.py` `L201-L319`, `R30_C3`).
- Enforced `require_aware_datetime(msg.expires_at)` inside `_publish_verify.verify_approval_binding` (`L151-L178`, `R30_C4`) and `_reconcile.validate_reconcile_approval_fields` (`L318-L344`), and enforced strict `require_schema_version` (`type(v) is int`) across `LockHwmState`, `PolicyBundleState`, `_require_policy_v2`, `_require_pol_lock_v2`, `_publish_verify.require_export_ready`, `ExportIntentRecord.validate_header`, and `_schema.py`.
- Closed `6e63b767` Defects `1b`–`1c`: checked `isinstance(..., FilterPolicy)` & `isinstance(archive, PublicBundleArchive)` + `manifest`/`files` (`assert_archive_privacy_clean` preserving `test_round7_p1`), `require_str_tokens` in `scan_for_internal_leaks`, `raw.__post_init__()` in `_schema._parse_o1`/`_parse_repos`, `self.public_id.__post_init__()` in `PublicManifestSkillEntry`/`PublicRevocationEntry` (keeping element-level `bad_res` deferral for `test_round7_p1`), pre-sort structure checks in `inspect_public_bundle_readiness` (`sp6_public_bundle.py` `L106-L171`), `StagedPublicBundle` nested `manifest`/`files`, `SkillCandidate` `skill_ref.__post_init__()`, `ExternalPublishedRegistry.record_received`, `restore_main_store`, `is_skill_or_resource_blocked`, `safe_rejected_destination`/`reject` `RejectCode` checks, and `_reconcile` entry guards.
- Required non-empty `resources` (`bool(self.resources)`) on `PublicManifestSkillEntry` (`models.py` `L314-L332`, `R30_C5`) and `ExportedSkillRecord` (`L447-L460`); updated `test_sp6_public_bundle_oracle.py` (`L169`, `L177`, `L186-L187` checking `DISALLOWED`, `source_digest`, `expected_security_markers_preserved`) and `sp6-public-bundle-revocation.md` (`L81`, `L168`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Non-empty `resources` and strict schema checks hold uniformly across commit, migration, and completion. |
| 2. Restore, rollback and migration rewind state | fixed here | `_schema._parse_o1`, `_parse_repos`, `restore_main_store`, and `migrate_v1_store_state` reject corrupt pre-built/float/naive inputs (`6e63b767` `1c`). |
| 3. Old binaries, old data, version fences | fixed here | `require_schema_version` rejects `2.0`/`1.0`/`True` consistently across v1 migration and v2 fences. |
| 4. Every path to the same invariant | fixed here | Closed every sibling entry point from `6e63b767` Defects `1a`–`1c` while keeping `test_round7_p1`, `test_r22_c_p1`, `test_cd_r19_p1_3` green. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `MAX_BUNDLE_SKILLS` / `MAX_RESOURCE_BYTES` caps checked before candidate iteration in staging and readiness. |
| 6. Authority, identity and scope | fixed here | `PublicManifestSkillEntry` and `PublicRevocationEntry` validate `PublicSkillId.__post_init__()` cleanly. |
| 7. Fail closed at limits and on the unknown | fixed here | Zero `AttributeError`/`TypeError` leaks on `"bad"` archive, `"bad"` `FilterPolicy`, `123`/`"ab"` tokens, naive `expires_at` (`R30_C4`), or empty `resources` (`R30_C5`). |
| 8. What actually left, and to whom | fixed here | `safe_rejected_destination` scrubs batch `cand_tokens` across both staging and publish failures (`R30_C3`). |
| 9. The world outside the daemon | holds | Oracle tests verify `expected_security_markers_preserved`, `source_digest` parity, and `DISALLOWED` matrix rows. |
| 10. Evidence and oracles | fixed here | [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L219-L332), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py#L161-L190), and `R30_C3..C5` kills (`0.24–0.35s`) verify every closure. |
| 11. The document agrees with itself | fixed here | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md#L81) & `L168` updated to positive-control + single-condition twin framing. |

---

## Stream D Findings (`codex-review-r29-d`: `2 P1`, `5 P2`)

### `R30-D-1`: Phase-2 `challenge_preview` Challenge Binding & Preserved Preview and `< 1024` Grant Capacity Before Nonce Burn (`D-P1-1`, `D-P1-2`)

#### 1. Invariant
Phase-2 `approve_proposal` must bind the submitted `ApprovalMessage` (`nonce`, `expires_at`, `subject_id`) to `record.challenge_preview` (preserving `record.challenge_preview` untouched on approval rather than mutating it to the caller's nonce), and `issue_recovery_grant` must check strict `< 1024` active grant capacity (`len >= 1024` failing closed) before burning `apply_approval.nonce`.

#### 2. Sibling Sweep
Checked [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L127-L173), [`proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L248-L343), [`test_sp6_review_round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L333-L391), and [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md#L23-L32):
- Added `require_challenge_match: bool = False` inside `matches_approval_message` (`L127-L173`), validating `msg.nonce == challenge.nonce`, `msg.expires_at == challenge.expires_at`, and `msg.subject_id == record.subject_id`, and passed `require_challenge_match=True` inside `approve_proposal` (`L316`, `R30_D1`) while keeping `record.challenge_preview` intact (`challenge_preview` no longer replaced).
- Updated `issue_recovery_grant` (`L248-L290`) to enforce `if len(live.policy.active_recovery_grants) >= 1024: return ..., "recovery_grant_limit_exceeded"` BEFORE `verify_apply_approval(..., consume_nonce=False)` and atomic nonce consumption (`R30_D2`), guaranteeing zero nonce loss at full `1024` capacity while permitting retry on freed space.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Full-capacity grant rejection (`len == 1024`) leaves `consumed_nonces` untouched (`R30_D2`). |
| 2. Restore, rollback and migration rewind state | holds | Preserved `challenge_preview` + `expected_phase2_receipt_id` maintain deterministic Phase-2/Phase-3 linkage. |
| 3. Old binaries, old data, version fences | holds | `apr-rcpt-` and `apply-rcpt-` domain separation remain preserved. |
| 4. Every path to the same invariant | fixed here | Direct `approve_proposal` + C6 Phase-3 `expected_phase3_resource_digests` inherit immutable Phase-2 challenge binding (`R30_D1`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Two pending C6 proposals on identical revision/scope keep disjoint `challenge_preview.nonce` bindings so cross-proposal nonces fail closed. |
| 6. Authority, identity and scope | fixed here | Altered `nonce`, `expires_at`, or cross-challenge approvals fail closed before nonce burn. |
| 7. Fail closed at limits and on the unknown | fixed here | `len == 1024` (`>= 1024`) fails closed ahead of grant creation and nonce burn (`test_r30_d_p1_2` `L358-L391`). |
| 8. What actually left, and to whom | holds | Rejected approvals/grants record zero head/checkout side effects and empty nonce additions. |
| 9. The world outside the daemon | holds | Live drift checks precede grant minting and apply cleanly. |
| 10. Evidence and oracles | fixed here | Killed by `R30_D1` (`0.43s`) and `R30_D2` (`0.26s`), verified in [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L333-L391). |
| 11. The document agrees with itself | fixed here | [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md#L23-L32) & `L66` specify `require_challenge_match=True` and strict `< 1024` grant capacity. |

---

### `R30-D-2`: Upfront `ApprovalChannel` Validation, Pre-Traversal Collection Caps, `C<->D` Single-Field Isolation, and Eligibility Doc Parity (`D-P2-1`..`D-P2-5`)

#### 1. Invariant
Proposal approval helpers must validate `type(channel) is ApprovalChannel` and `isinstance(msg, ApprovalMessage)` before channel-set membership lookup, every bounded collection (`SkillRevisionSpec.resource_digests`, `_check_targets_at_generation` `world.targets`/`targets`, `matches_approval_message`, `validate_apply_grant_binding`, and Stream C `stage_public_bundle`/`verify_pre_publish` candidate counts) must check cardinality limits before traversing elements or building auxiliary dicts/sets, bidirectional `C<->D` tests must isolate every distinct field across Phase-2, direct Phase-3, and `issue_recovery_grant`, and proposal design docs must match exact runtime rules (`>=1` verified shell harness, `absent-to-absent` base head, `_MAX_TARGETS = 1024`).

#### 2. Sibling Sweep
Checked [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L127-L299), [`proposal_gen/models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L275-L311), [`generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L119-L141), [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L293-L343), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L244-L316), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py#L386-L476), [`test_sp6_review_round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L392-L495), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md#L43-L67), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md#L302-L304):
- Enforced upfront `type(channel) is ApprovalChannel` and `isinstance(msg, ApprovalMessage)` in `verify_apply_approval` (`L241-L289`, `R30_D3`) & `approve_proposal`.
- Added pre-traversal cardinality caps BEFORE element loops/indexes/sets: `SkillRevisionSpec.__post_init__` (`models.py` `L298`: `tuple` & `<= 1024`), `_check_targets_at_generation` (`generator.py` `L119-L124`: `<= _MAX_TARGETS` `1024`), `matches_approval_message` (`_drift.py` `L140`, `R30_D4`), `validate_apply_grant_binding` (`L190-L199`), and `stage_public_bundle`/`verify_pre_publish` (`exporter.py` `L239-L309`, checking `MAX_BUNDLE_SKILLS` upfront and hoisting `revoked` set outside candidate loop).
- Added isolated `C<->D` matrix (`round30_cd.py` `L428-L495`) varying `action`, `recovery_scope`, `subject_id`, and `resource_digests` across Phase-2, direct Phase-3, and `issue_recovery_grant` with pre/post checks on nonces, grants, heads, intents, and registries.
- Fixed `sp6-change-proposal-oracle.md` (`L43`, `L47` `>=1` shell harness `VERIFIED`, `L65` `live.skill_head_ref != record.base_skill_head_ref`, `L67` `_MAX_TARGETS = 1024`) and `sp6-handover-ledger.md` (`L302`, `L304` `<= 1024` / `> 1024`), backed by `test_sp6_proposal_oracle.py` (`L386-L390`, `L470-L476`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Bidirectional rejections across Phase 2/3 & grant issuance leave durable intent/nonce sets untouched. |
| 2. Restore, rollback and migration rewind state | holds | Disappeared existing `skill_head_ref` invalidates drift while new-skill absent-to-absent stays valid. |
| 3. Old binaries, old data, version fences | fixed here | Non-`ApprovalChannel` strings (`"ssh_sk"`) fail closed with `BrainError(INVALID_INPUT)` BEFORE `in SIGNER_CHANNELS` coercion (`R30_D3`). |
| 4. Every path to the same invariant | fixed here | Generation, direct apply, grant validation, staging, and pre-publish enforce `<= 1024` / `<= MAX_BUNDLE_SKILLS` prior to traversal. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Sentinel elements at index `1024` / `MAX_BUNDLE_SKILLS` are never touched by element loops (`R30_D4`). |
| 6. Authority, identity and scope | fixed here | Single-field `action`, `recovery_scope`, `subject_id`, and `resource_digests` isolation proved in both `C->D` and `D->C`. |
| 7. Fail closed at limits and on the unknown | fixed here | Empty `connected_harnesses=()` fails `compute_terminal_eligibility` (`test_sp6_proposal_oracle.py` `L389`). |
| 8. What actually left, and to whom | fixed here | Zero uploads/intents/commits on rejected `C<->D` cross-stream requests. |
| 9. The world outside the daemon | holds | Checkout filesystem tree hash verified unchanged; physical apply remains SP1 Phase 3. |
| 10. Evidence and oracles | fixed here | Killed by `R30_D3` (`0.29s`) and `R30_D4` (`0.33s`); verified in [`round30_cd.py`](../../tests/domain/test_sp6_review_round30_cd.py#L392-L495) and [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py#L386-L476). |
| 11. The document agrees with itself | fixed here | [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md#L43-L67) & [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md#L302-L304) align on `_MAX_TARGETS=1024`, `>=1` shell harness, and absent-head semantics. |

---

## Cross-Stream Documentation, Line-Ending, Anchor & Bundle Manifest Closure

### `R30-DOC-1`: Cross-Doc Anchor Sweep (`round20..29`), LF Normalization Across ALL `docs/`, Ledger `§1.4` & SHA Provenance, and Gap-Free Bundle Manifest (`A/B1/B2/C/D P2-5` & `6e63b767` `2`/`3`)

#### 1. Invariant
Every active SP6 design and fix-note document (`round20`..`round30`) must contain pure LF (`\n`) bytes, zero comma-joined line-range fragments, zero out-of-bounds line anchors, zero ambiguous backticked `#` line citations outside markdown links, exact `37/24/61/12/5/29/107` file & `152`-test counts, explicit Historical Round 23–30 Finding-to-Witness (`§1.4`) & 1-to-1 SHA->duration provenance, and gap-free Codex review bundles backed by an audited on-disk byte/SHA-256/LF manifest.

#### 2. Sibling Sweep
Checked ALL `5` files under `docs/design/` (`sp6-*.md`) and ALL `9` active `2026-12-06-sp6-round20..30-fix-notes.md` files alongside [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md#L28-L148):
- Fixed every remaining comma-joined fragment, OOB range, and backticked line span across `round20`, `round21`, `round22`, `round23`, `round24`, `round26`, `round27`, `round28`, `round29`, and `sp6-handover-ledger.md` (`Sp5InventoryRecord` `L206-L235`, app vs domain `8`/`27` split at `L28`, `round20_ab.py` `L51-L61` / `L368-L386` at `L308`, `§1.4` at `L132-L148`, and 1-to-1 historical SHA->duration mapping at `L327`).
- Normalized line endings to pure LF (`\n`) across **all** files under `docs/` (including previously untouched `sp6-metrics-report-oracle.md` and `round20-fix-notes.md`) so `CRLF_DOCS: []` holds repository-wide alongside `CRLF_PY: []`.
- Extended `check_docs_portability.py` to enforce comma ban on line anchors, single-range bounds across all `.py`/`.md`/`.json` targets, stray backtick `#` line-span ban, `0` `\r` bytes across SP6 `.py` and all `docs/**/*.md`, `git diff --check`, and exact `37/24/61/12/5/29/107` counts.
- Fixed Codex bundle generation headers (`build_codex_r30_bundles.py`) to embed FULL in-scope `70bad3ca..C2_R30_SHA` unified diffs (never `--stat` only for in-scope files), FULL `c2-r30-gates.txt`, FULL stream-scoped `mutation-receipts-r30.txt`, and emit an audited `codex-r30-bundle-manifest.txt` verified `< 795,000` B per bundle on disk with `0` CR bytes.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure documentation, validation, and evidence-packaging changes committed separately in Commit R30-2 (`docs/` only). |
| 2. Restore, rollback and migration rewind state | holds | Historical `d1c61cdb`..`8fa25533` receipts preserve exact 1-to-1 SHA -> duration pairs without overwriting past history. |
| 3. Old binaries, old data, version fences | holds | All historical R23–R29 fix notes preserve commit-scoped context while fixing live relative line bounds. |
| 4. Every path to the same invariant | fixed here | `check_docs_portability.py` now checks **all** 15 docs uniformly (`0` exemptions). |
| 5. Concurrency, shutdown and cutoffs | holds | Strict `< 795,000` byte UTF-8 LF cap enforced per bundle via `stat().st_size == len(utf8) < 795_000`. |
| 6. Authority, identity and scope | holds | Commit R30-1 (`412e9180`) isolates `src/` + `tests/`; Commit R30-2 isolates `docs/`; `cli/` and `tests/domain/__init__.py` stay absent. |
| 7. Fail closed at limits and on the unknown | fixed here | `check_docs_portability.py` and `capture_gates.py --check-docs` fail exit code `1` on any CRLF, OOB anchor, comma fragment, or missing 11-lens row. |
| 8. What actually left, and to whom | holds | Zero `file:` URIs, zero OS drive paths, zero worktree-specific paths across all `docs/`. |
| 9. The world outside the daemon | holds | Post-write byte counts, SHA-256 digests, and CR checks recorded in `codex-r30-bundle-manifest.txt`. |
| 10. Evidence and oracles | fixed here | Verified via `check_docs_portability.py` (`ALL_DOCS_PORTABLE_AND_VALID=True`) + `capture_gates.py 70bad3ca c2-r30-gates.txt --check-docs`. |
| 11. The document agrees with itself | fixed here | `sp6-handover-ledger.md`, design docs, `round20..30-fix-notes.md`, `c2-r30-gates.txt`, and `mutation-receipts-r30.txt` agree 1-to-1 across `107` files (`61` `.py`, `152` tests). |

---

## Commit R30-1 Verification Receipts, RED/GREEN/Mutation Logs & Blob SHAs

- **Commit R30-1 Code/Tests (`412e9180aa4516c32eb25dbaa669caf3b7791e5f`, base `70bad3ca0f0167c2e1ccef097cc5c1f04bb619ee`, `c1-r30-gates.txt`):**
  - Structural: `SP6_PY_COUNT: 61` (`37` source + `24` test), `OVER500: []`, `CRLF_PY: []`, `GIT_DIFF_CHECK_RC: 0`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF: ''`.
  - Gate 1 (`ruff check` on `61` `.py`): `RC: 0`, `All checks passed!`
  - Gate 2 (`lint-imports`): `RC: 0`, `Analyzed 218 files, 1366 dependencies`, `Contracts: 2 kept, 0 broken`.
  - Gate 3 (`mypy` on `37` source files): `RC: 0`, `Success: no issues found in 37 source files`.
  - Gate 4 (`pytest -q` on `tests/architecture/test_imports.py` + `24` `test_sp6*.py`): `RC: 0`, `152 passed, 11 warnings in 18.42s` (`9` arch + `143` domain; `0` SP6 warnings).
- **Round-30 RED / GREEN / `20/20` Mutation Receipts (`mutation-receipts-r30.txt`):**
  - `PART 1A` (`70bad3ca:src`): `test_sp6_review_round30_ab.py` -> `RC=2` (`1 error in 0.48s` on missing `_stats`); `test_sp6_review_round30_cd.py` -> `RC=1` (`8 failed, 1 passed in 0.78s`).
  - `PART 1B` (Pure behavioral probes `P01..P12`): `PROBE_RED_COUNT=12/12` (`RC=1`) on `70bad3ca:src` vs `PROBE_RED_COUNT=0/12` (`RC=0`) on `412e9180:src`.
  - `PART 1C` (`412e9180:src` across all `4` oracle suites + `round20_ab.py` + `round30_ab.py` + `round30_cd.py`): `RC=0` (`55 passed in 1.78s`).
  - `PART 2` (`20/20` strict single-site mutations on `412e9180:src`, `SUMMARY: killed=20/20 survived=[]`):
    - `R30_A1_red_local_blocks_fallback` (`calculator.py` `L308`, `RC=1`, `0.40s`) -> `test_r30_a_p1_1_red_local_blocks_exempt_nomination_fallback`
    - `R30_A2_pre_dedup_lesson_validation` (`metrics/__init__.py` `L254`, `RC=1`, `0.32s`) -> `test_r30_a_p1_2_pre_dedup_lesson_benefit_validation`
    - `R30_A3_explicit_null_completeness_rejected` (`sp6_report.py` `L86`, `RC=1`, `0.25s`) -> `test_r30_a_p1_3_explicit_null_observation_completeness_rejected`
    - `R30_A4_event_seq_patch_ordering` (`_funnel_helpers.py` `L113`, `RC=1`, `0.29s`) -> `test_r30_a_p2_1_event_seq_read_ack_patch_ordering`
    - `R30_B1_mixed_focal_strategies` (`evaluator.py` `L192`, `RC=1`, `0.21s`) -> `test_r30_b_p1_1_focal_strategy_persistence_and_mixed_rejection`
    - `R30_B2_classify_non_legacy_omitted_focal_strategy` (`_classify.py` `L379`, `RC=1`, `0.42s`) -> `test_r30_b_p1_1_focal_strategy_persistence_and_mixed_rejection`
    - `R30_B3_task_anomaly_isolation` (`evaluator.py` `L428`, `RC=1`, `0.31s`) -> `test_r30_b_p1_2_task_anomaly_isolation_does_not_poison_unrelated_lessons`
    - `R30_B4_peeking_requires_sequential_adjusted_alpha` (`holdout/models.py` `L453`, `RC=1`, `0.29s`) -> `test_r30_b_p1_3_sequential_adjusted_alpha_and_ci_95_invariant`
    - `R30_B5_sequential_effective_alpha` (`evaluator.py` `L257`, `RC=1`, `0.23s`) -> `test_r30_b_p1_3_sequential_adjusted_alpha_and_ci_95_invariant`
    - `R30_B6_opt2_show_requires_in_denominator` (`_validate.py` `L145`, `RC=1`, `0.34s`) -> `test_r30_b_p2_1_option_ii_denominator_work_idem_and_interior_prob`
    - `R30_B7_strict_parser_non_legacy_seq` (`_classify.py` `L396`, `RC=1`, `0.49s`) -> `test_r30_b_p2_2_sequence_type_guards_and_strict_parser_non_legacy`
    - `R30_C1_restore_merges_live_intents` (`revocation.py` `L413`, `RC=1`, `0.62s`) -> `test_r30_c_p1_1_restore_preserves_live_intents_and_reconcile_requires_exported`
    - `R30_C2_post_commit_license_reverify` (`_publish_verify.py` `L274`, `RC=1`, `0.39s`) -> `test_r30_c_p1_2_snapshot_immutability_and_post_commit_pre_emit_reverify`
    - `R30_C3_rejected_dest_scrubs_batch_tokens` (`sp6_public_bundle.py` `L295`, `RC=1`, `0.35s`) -> `test_r30_c_p2_1_rejected_destination_scrubs_batch_forbidden_tokens`
    - `R30_C4_verify_publish_aware_expires_at` (`_publish_verify.py` `L154`, `RC=1`, `0.27s`) -> `test_r30_c_p2_2_hook_callability_naive_expiry_schema_and_pre_traversal_caps`
    - `R30_C5_non_empty_manifest_resources` (`public_bundle/models.py` `L322`, `RC=1`, `0.24s`) -> `test_r30_c_p2_3_non_empty_resources_enforced_across_models_and_lifecycle`
    - `R30_D1_phase2_challenge_match_preserved` (`proposal_gen/oracle.py` `L316`, `RC=1`, `0.43s`) -> `test_r30_d_p1_1_phase2_challenge_match_and_preserved_preview`
    - `R30_D2_grant_capacity_strict_1024` (`proposal_gen/oracle.py` `L254`, `RC=1`, `0.26s`) -> `test_r30_d_p1_2_recovery_grant_capacity_checked_before_nonce_burn`
    - `R30_D3_verify_apply_strict_channel_type` (`proposal_gen/_drift.py` `L253`, `RC=1`, `0.29s`) -> `test_r30_d_p2_2_pre_traversal_caps_and_strict_approval_channel_type`
    - `R30_D4_matches_approval_pre_traversal_cap` (`proposal_gen/_drift.py` `L140`, `RC=1`, `0.33s`) -> `test_r30_d_p2_2_pre_traversal_caps_and_strict_approval_channel_type`
- **All `33` Modified / Created Files in Commit R30-1 (`412e9180aa4516c32eb25dbaa669caf3b7791e5f`):**
  - `src/superbrain/application/_sp6_bundle_helpers.py`: `312L` (`1a9655a4c0aa9095c0c0802e7389e7ee7462b88d`)
  - `src/superbrain/application/_sp6_bundle_privacy.py`: `388L` (`0033f6ffe2a97544e9c066168765b145ecf1f175`)
  - `src/superbrain/application/sp6_public_bundle.py`: `390L` (`23288503915a6d66b31d4a54fe61ea16ddc8663f`)
  - `src/superbrain/application/sp6_report.py`: `499L` (`93f355dd015fc780714826ab52a2a40dd0650e09`)
  - `src/superbrain/domain/improvement/proposal_gen/_drift.py`: `289L` (`b6225e36de4c7316a442d938e64d7eec766ed687`)
  - `src/superbrain/domain/improvement/proposal_gen/generator.py`: `426L` (`6c7620d9effb1682024ae29308a385d7eb195ee8`)
  - `src/superbrain/domain/improvement/proposal_gen/models.py`: `498L` (`2f749986b7cb335df3dcc7d176127b47bda12b79`)
  - `src/superbrain/domain/improvement/proposal_gen/oracle.py`: `494L` (`1c641e4140c0a0f4f30a34b77a4e8c8f45dcb0d7`)
  - `src/superbrain/domain/improvement/public_bundle/_guards.py`: `140L` (`feb5bd01d434325567d81f002ab80a3351da25f1`)
  - `src/superbrain/domain/improvement/public_bundle/_leak_scan.py`: `205L` (`b3eee2e06450715b859adbcdeeccfd6fec7c009b`)
  - `src/superbrain/domain/improvement/public_bundle/_publish_verify.py`: `282L` (`e30ade163ea26084bc196948bd4254517be88a50`)
  - `src/superbrain/domain/improvement/public_bundle/_reconcile.py`: `497L` (`5f05715fbc7aa42d6949b4d56650ed8708dba88b`)
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `315L` (`bc725802405dc4a1ea46770ad455edfaf5518ba6`)
  - `src/superbrain/domain/improvement/public_bundle/exporter.py`: `377L` (`0a404e8e99efbc2bfaaca7eb1be18f2d493f3a73`)
  - `src/superbrain/domain/improvement/public_bundle/models.py`: `498L` (`c9c3a0c3a2dfa1d0382c6d3fbe22ef8d3ed57b74`)
  - `src/superbrain/domain/improvement/public_bundle/revocation.py`: `498L` (`73a6463f76d4623b081b68027055794e26d3f984`)
  - `src/superbrain/domain/measurement/holdout/_classify.py`: `427L` (`6b9d4166fdc4b5811c5f051faee7f4e1d51914b2`)
  - `src/superbrain/domain/measurement/holdout/_stats.py`: `65L` (`db6b097e6176478f94e835ed8e4260cbe1cc5f7b`)
  - `src/superbrain/domain/measurement/holdout/_validate.py`: `209L` (`019a2c4d9e0381192af9d0fb0f8946bc86427ca7`)
  - `src/superbrain/domain/measurement/holdout/evaluator.py`: `496L` (`ab3a1978f8f69ed8b0bbbe99be50b9101b124b50`)
  - `src/superbrain/domain/measurement/holdout/models.py`: `495L` (`73e6ab6f488470d99a6770e6c89aafa6ae678899`)
  - `src/superbrain/domain/measurement/holdout/simulator.py`: `498L` (`53eadd00aa7d72ceadc4d68abfc111448fef1827`)
  - `src/superbrain/domain/measurement/metrics/__init__.py`: `406L` (`c5fce61a96cf7b508c7a179bd463aaa800d3c1ca`)
  - `src/superbrain/domain/measurement/metrics/_funnel_helpers.py`: `118L` (`1cf78968fd2390d164e139db82ea8af70068a8a1`)
  - `src/superbrain/domain/measurement/metrics/calculator.py`: `485L` (`9f4dba1f651219995efb022e35759a3d9debaf8a`)
  - `src/superbrain/domain/measurement/metrics/models.py`: `492L` (`6e1efe64e614f13135797a05ca99c921857ba5d2`)
  - `tests/domain/test_sp6_holdout_oracle.py`: `496L` (`f431746a3c2eb21dcad73975896b32a1d19a0b77`)
  - `tests/domain/test_sp6_metrics_oracle.py`: `497L` (`6e1234d5e4974e7e28ca63074899146688958e16`)
  - `tests/domain/test_sp6_proposal_oracle.py`: `498L` (`8b7ca5654b66a742bc4c9033c801536c688d682a`)
  - `tests/domain/test_sp6_public_bundle_oracle.py`: `497L` (`9a46f5e3beec4979cf88adb77b84e14c214c886c`)
  - `tests/domain/test_sp6_review_round20_ab.py`: `392L` (`6f1f9865bb3fa5f2a13aa2647e16c275728a7600`)
  - `tests/domain/test_sp6_review_round30_ab.py`: `382L` (`0092d0891caca3ae00452f6fff4dbbee6150e94c`)
  - `tests/domain/test_sp6_review_round30_cd.py`: `495L` (`c5649da90c66d54f82c444d8c0a05c71f079b4c2`)
