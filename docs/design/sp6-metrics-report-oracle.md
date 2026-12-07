# SP6 Stream A: Metrics & Report Oracle Design Specification

## 1. Pinned Baseline & Ownership

- **`spec_path`**: `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`
- **`spec_sha256`**: `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`
- **`base_commit`**: `ea38307d415a539d7c2194e62f6ecb25585cb760` (branch `sp6_parallel_work`)
- **Primary spec sections**: §§5.4, 5.7, 6.1, 7.2, 8.8, 9, 11.4, 12.1, 12.2, 12.3, 14.2, 15, 19
- **Plan source**: `docs/superpowers/plans/2026-12-06-sp6-parallel-work.md` (§A)

Owned implementation files:

- [src/superbrain/domain/measurement/__init__.py](../../src/superbrain/domain/measurement/__init__.py) (exact 1-line package marker)
- [src/superbrain/domain/measurement/metrics/_funnel_helpers.py](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py)
- [src/superbrain/domain/measurement/metrics/models.py](../../src/superbrain/domain/measurement/metrics/models.py)
- [src/superbrain/domain/measurement/metrics/calculator.py](../../src/superbrain/domain/measurement/metrics/calculator.py)
- [src/superbrain/domain/measurement/metrics/__init__.py](../../src/superbrain/domain/measurement/metrics/__init__.py)
- [src/superbrain/application/sp6_report.py](../../src/superbrain/application/sp6_report.py)
- [tests/domain/test_sp6_metrics_oracle.py](../../tests/domain/test_sp6_metrics_oracle.py)
- Fixtures:
  - [tests/fixtures/sp6/metrics/funnel_retries_and_dups.json](../../tests/fixtures/sp6/metrics/funnel_retries_and_dups.json)
  - [tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json](../../tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json)
  - [tests/fixtures/sp6/metrics/passive_missing_capture_flags.json](../../tests/fixtures/sp6/metrics/passive_missing_capture_flags.json)
  - [tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json)
- `src/superbrain/cli/` untouched; no `tests/domain/__init__.py`.

---

## 2. Formal Metric Dictionary (`METRIC_DICTIONARY`)

All 25 metrics are defined in `superbrain.domain.measurement.metrics.METRIC_DICTIONARY` and exposed cleanly via `get_metric_dictionary().to_json()`. The table below summarizes all 25 metrics in `METRIC_DICTIONARY` (matching all 25 `metric_id`s, ordering, categories, claim labels, and key filter/coverage contracts verified in `test_sp6_metrics_oracle.py`). Every passive, funnel, skill-loop, and trend metric is pinned to `ClaimLabel.CORRELATIONAL` (`"tương quan"`), or `ClaimLabel.UNAVAILABLE` (`"unavailable"`) when `automatic_capture == false`, repo policy is missing, a passive slice has zero observed tasks (`obs_t == 0`), or a trend period has no observed tasks, deliveries, or settled Jev invocations. Only `lesson_benefit_holdout` may receive `ClaimLabel.CAUSAL` (`"nhân quả"`) when `deployment_mode == "multi_user"`, `quality_gates_passed == true`, `failure_reasons == ()`, `control_n >= 30`, `treatment_n >= 30`, and finite estimate + CI exist.

| `metric_id` | Category | Definition | Numerator | Denominator | Scope | Dedup Key | Filter Conditions | Observation Coverage Fields | Claim Label |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `skill_selected` | `skill_funnel` | L1 nominations in prepare_task(mode=work) | nominated skill_refs | work deliveries | `(skill_ref, variant, repo, harness, os, selector)` | `(delivery_id, skill_ref)` | `mode=='work'; excludes discover/redacted` | `denominator`, `served_only_count`, `explicit_served_count`, `unattributed_local_digest_match_count` | `tương quan` |
| `skill_served_delivery` | `skill_funnel` | L2 flushed Delivery ServedReceipts | delivery served_only receipts | nominated deliveries | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `read_mode=='delivery' & state=='served_only'` | same as above | `tương quan` |
| `skill_read_ack` | `skill_funnel` | L3 client-confirmed ReadAcks bound to Delivery receipt | valid ReadAcks | delivery served receipts | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `matching task/principal/ref/resource_digests` | same as above | `tương quan` |
| `skill_served_only` | `skill_funnel` | Delivery ServedReceipts without valid ReadAck | unacked delivery receipts | delivery served receipts | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `never promoted to read_ack/observed` | same as above | `tương quan` |
| `skill_explicit_served` | `skill_funnel` | Explicit out-of-band reads isolated from delivery | explicit served receipts | explicit read attempts | `(skill_ref, repo, harness, os)` | `served_receipt_id` | `read_mode=='explicit' & state=='served_only'` | same as above | `tương quan` |
| `skill_agent_claimed` | `skill_funnel` | L4 agent-reported applied_refs claims | agent_reported claims | tasks/deliveries | `(skill_ref, variant, repo, harness, os)` | `(task_id, delivery_id, skill_ref)` | `agent-declared only; unlinked requires 5-tuple work_ctx & non-redacted` | same as above | `tương quan` |
| `skill_observed` | `skill_funnel` | L5 verified_host observations bound to Delivery | verified_host delivery obs | delivery tasks | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `excludes local_only_without_delivery & unverified` | same as above | `tương quan` |
| `skill_cross_repo_reuse` | `skill_loop` | Valid Delivery ReadAck loads outside origin_repo_id | ReadAcks where repo != origin_repo | valid ReadAcks | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `excludes served_only/explicit/local` | same as above | `tương quan` |
| `skill_cross_harness_reuse` | `skill_loop` | Valid Delivery ReadAck loads outside origin_harness | ReadAcks where harness != origin | valid ReadAcks | `(skill_ref, variant, repo, harness, os)` | `(delivery_id, skill_ref)` | `excludes served_only/explicit/local` | same as above | `tương quan` |
| `skill_post_use_patch_rate` | `skill_loop` | Skill patch rate after ReadAck delivery use | tasks patching base_ref after ReadAck | tasks with ReadAck | `(skill_ref, repo, harness, os)` | `(task_id, base_ref)` | `denominator>0 else insufficient_data` | same as above | `tương quan` |
| `error_signature_repeat_before_after` | `skill_loop` | Repeat error rate before vs after skill | repeat tasks in cohort | observed cohort tasks | `(repo, harness, error_signature)` | `(task_id, error_signature)` | `automatic_capture==true` | `capture_tier`, `capture_gaps_count`, `capture_gaps_estimated_events`, `denominator`, `unknown_count` | `tương quan` |
| `agent_vs_review_skill_rate` | `skill_loop` | Agent-authored vs review-authored skill rate | tasks authored per actor | tasks with skill material | `(repo, harness)` | `task_id` | `automatic_capture==true & has_skill_material` | same as above | `tương quan` |
| `handoff_rehearsal_results` | `skill_loop` | Handoff rehearsals by outcome & native/fixture | rehearsal counts | total rehearsals | `(direction, evidence_kind)` | `rehearsal_id` | `fixture never counted as native` | `denominator` | `tương quan` |
| `task_observed_outcomes` | `passive_signal` | Known success/failure vs explicit unknown outcomes | complete known outcomes (capture_tier != unavailable) | all tasks in slice | `(repo, harness, task_kind)` | `task_id` | `missing/partial/unavailable stays unknown` | `capture_tier`, `capture_gaps_count`, `capture_gaps_estimated_events`, `denominator`, `unknown_count` | `tương quan` |
| `user_correction_rate` | `passive_signal` | Observed tasks with user corrections | tasks with corrections > 0 | observed tasks | `(repo, harness, task_kind)` | `task_id` | `automatic_capture==true; unavailable->excluded` | same as above | `tương quan` |
| `repeat_error_after_lesson_rate` | `passive_signal` | Tasks with repeat error after lesson | tasks with repeat==true | tasks with non-null flag | `(repo, harness, task_kind)` | `task_id` | `automatic_capture==true; None->unknown` | same as above | `tương quan` |
| `tool_error_rate` | `passive_signal` | Failed tool calls over known-outcome calls | sum(failed) | sum(success + failed) | `(repo, harness, task_kind)` | `task_id` | `automatic_capture==true; unknown never success` | same as above | `tương quan` |
| `session_turns_tokens_duration` | `passive_signal` | Per-session turns, tokens, and duration | sum(available values) | sessions providing field | `(repo, harness)` | `session_ref` | `automatic_capture==true; None->unavailable` | `capture_tier`, `denominator`, `unavailable_count` | `tương quan` |
| `time_to_green_test_ms` | `passive_signal` | Mean ms to first green test | sum(time_to_green_ms) | tasks reaching green | `(repo, harness, task_kind)` | `task_id` | `automatic_capture==true; None->unavailable` | `capture_tier`, `capture_gaps_count`, `capture_gaps_estimated_events`, `denominator`, `unknown_count` | `tương quan` |
| `handoff_updates_staleness_constraints` | `passive_signal` | Handoff updates, takeover staleness, proposals | updates/staleness/proposals | tasks/takeovers | `(repo, harness, task_kind)` | `task_id` | `automatic_capture==true` | same as above | `tương quan` |
| `jev_cost_split` | `cost` | Jev cost split: known, unknown, unreconciled + drift | Decimal sum per state | Jev invocations | `owner/store` | `invocation_id` | `unknown never 0; drift vs pinned price` | `denominator`, `unknown_count`, `unreconciled_reservation_count` | `tương quan` |
| `approval_assurance_distribution` | `governance` | Approvals by AssuranceLevel, channel, risk | approval count | all approvals | `owner/store` | `approval_id` | `assurance matches channel` | `denominator` | `tương quan` |
| `active_durability_tier` | `storage` | Published OS/filesystem durability tier | active tier | 1 active store | `data_root` | `store` | `power_loss_durable only if confirmed` | `active_tier` | `tương quan` |
| `lesson_benefit_holdout` | `holdout` | Standalone lesson ITT benefit + CI | treatment - control | enrolled tasks per arm | `(lesson_ref)` | `task_id` | `causal iff multi_user & quality_gates_passed & no failure_reasons & n>=30/arm & finite estimate+CI` | `control_n`, `treatment_n`, `quality_gates_passed` | `nhân quả` |
| `sp6_period_trends` | `trends` | Period buckets for work deliveries, errors, Jev cost | period-scoped counts & sums | period records | `period_id` | `(period_id, entity_id)` | `insufficient_data when <2 periods` | `denominator`, `unknown_count` | `tương quan` |

> **Implementation note on `automatic_capture == true` filters**: In `compute_passive`, `compute_skill_loop`, and `_compute_trends`, tasks with `capture_tier == CaptureTier.UNAVAILABLE` are always excluded from observed denominators (`obs_tl`, `sl_obs`), skill-loop cohorts (including `error_signature_repeat_before_after`, which deduplicates `error_signatures` per task via `dict.fromkeys` so each `(task_id, error_signature)` counts at most once alongside requiring `repeat_error_after_lesson is not None`), and trend error/correction rates. For `task_observed_outcomes`, `known_outcome_count` counts complete known `(SUCCESS, FAILURE)` outcomes with `capture_tier != CaptureTier.UNAVAILABLE` (including verified and unverified host capture when automatic capture is enabled), while unobserved/partial/unavailable tasks remain explicitly accounted for in `unknown_outcome_count` and `unavailable_count` (`nt - obs_t`).

---

## 3. Strict 5-Level Separation, `SkillRef`, Version Fence, and Isolation

1. **Five orthogonal levels (never conflated)**:
   - **Level 1 (`selected`)**: Work deliveries (`mode == "work"`) nominating `SkillRef` in `prepare_task`. `mode == "discover"` deliveries are excluded completely and tracked in `funnel_audit.excluded_discover_count`. Identical retries (`replayed=True/False`, identical semantic fields) dedup cleanly on `delivery_id` (`deduped_delivery_replay_count`); conflicting duplicate payloads fail closed with `BrainError(INTEGRITY_FAILURE)`.
   - **Level 2 (`served`)**: Flushed `SkillSendReceiptRecord` (`ServedReceipt`) with `read_mode == "delivery"` matching nominated `(delivery_id, task_id, principal_id, repo_id, harness_id, skill_ref)` and `state == "served_only"`. `state == "pending"` / `"unknown"` go to `unverified_send_attempt_count`; `state == "no_longer_eligible"` (e.g., pin change between two deliveries) goes to `blocked_no_longer_eligible_count`; `read_mode == "explicit"` stays in `explicit_served_count`.
   - **Level 3 (`read_ack`)**: `SkillReadAckRecord` bound to a valid Delivery `ServedReceipt` matching `(served_receipt_id, task_id, principal_id, skill_ref)` and exact sorted `resource_digests`. Duplicate ACKs for the same `served_receipt_id` increment `duplicate_read_ack_ignored_count`; mismatched ACKs fail to promote (`invalid_read_ack_count`) and leave the delivery in `served_only`.
   - **Level 4 (`agent_claimed`)**: Unverified agent claims (`AgentSkillClaimRecord`). Never promotes `read_ack` or `observed`; unlinked claims (`delivery_id is None`) count only when `(task_id, principal_id, repo_id, harness_id, os_name)` matches a `mode == "work"` delivery (`work_ctx`), excluding `discover`-only tasks, cross-context deliveries, and claims without any `work` delivery.
   - **Level 5 (`observed`)**: Host observation (`ObservedSkillUseRecord`) with `source_verification == "verified_host"`, `local_only_without_delivery == False`, `delivery_id` present, non-empty `resource_digests`, and exact match against a Delivery `ServedReceipt` on `(delivery_id, task_id, principal_id, repo_id, harness_id, skill_ref, resource_digests)`. Redaction lookup maps (`redacted_by_delivery`, `redacted_by_work_ctx`) are populated exclusively from `mode == "work"` deliveries scoped by 5-tuple `WorkCtx = (task_id, principal_id, repo_id, harness_id, os_name)` and evaluated via [`is_redacted_in_work_ctx`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L70-L82) with `work_ctx_by_delivery`, so `discover` or foreign-`WorkCtx` redactions never suppress clean same-context `WORK` deliveries or local fallback. Without a bound Delivery `ServedReceipt`, `VERIFIED_HOST` local files with non-empty `resource_digests` and `not red_local` (`_is_red(sid, o_ctx, None)` in the same `WorkCtx`) increment `unattributed_local_digest_match_count` per `A-P2` (contributing `0` to `observed`, `read_ack`, and `selected`), whereas `red_local` suppresses fallback into `unverified_observed_count`.
   - **Post-use Patch Causal Order (`event_seq`)**: `SkillReadAckRecord` and `SkillPatchEventRecord` carry optional positive `event_seq: int | None` (`require_positive_int`, `>= 1`); `compute_funnel` deduplicates `ReadAck`s using earliest `event_seq` (`min` finite `event_seq`, ignoring `None` when a valid `event_seq` exists, independent of input arrival order) and whenever patch `event_seq` and matching `(task_id, principal_id)` `ReadAck` `event_seq` are present, `patch_allowed_and_acked` requires `ack.event_seq < patch.event_seq` (and fails closed when `principal_id=None` across multiple slice principals) to credit `patches_after_read_ack` (`patches_without_read_ack` otherwise).
   - **Strict Enum Nulls & Pre-Dedup Validation**: `_en` in `sp6_report.py` distinguishes missing JSON keys (`key not in obj and default is not None`) from explicit JSON `null` (`"observation_completeness": null` -> `BrainError(INVALID_INPUT)`). `_compute_lessons` validates `Sequence` type (excluding `str`/`bytes`/`bytearray`/`memoryview`), `LessonBenefitInput` elements, and `item.__post_init__()` BEFORE `dedup_by_key` so malformed duplicate records cannot raise `INTEGRITY_FAILURE` or bypass invariant checks.
2. **Delivery & Task Units + Breakdowns**:
   - Every slice keys cleanly on `((skill_id, revision_epoch, revision, digest), repo_id, harness_id, os_name)` and attaches `variant_id` (or `"unregistered"`) plus `rules_selected` / `jev_selected` (`SelectorPath`) counts.
   - Because two `SkillRef`s with identical `(skill_id, revision)` across two `revision_epoch`s after a restore carry distinct 4-tuples, restore collisions never collapse slices.
   - Deduplication unit at delivery level is `(delivery_id, skill_ref)` alongside distinct `task_id` (`*_tasks` fields), guaranteeing `0 <= read_ack <= served <= selected`, `served_only == served - read_ack`, and `observed <= served`.
3. **Spec-Pin Version Fence (`MetricsOracleInput` & `parse_metrics_input`)**:
   - Both `MetricsOracleInput.__post_init__` (domain layer) and `parse_metrics_input` (application layer) enforce exact match of `(spec_path, spec_sha256, base_commit)` against `(PINNED_SPEC_PATH, PINNED_SPEC_SHA256, PINNED_BASE_COMMIT)`. Any mismatch fails closed with `BrainError(ErrorCode.UNSUPPORTED_VERSION, "spec pin mismatch")` instead of silently computing oracle metrics against stale or foreign spec revisions.
4. **Passive `task_kind` & `CaptureTier.UNAVAILABLE` Isolation**:
   - `compute_passive` joins `SessionTelemetryRecord` rows to `TaskObservationRecord` via `tasks_by_id.get(s.task_id)` and groups sessions by `(s.repo_id, s.harness_id, st_t.task_kind if st_t is not None else "unknown")`, preventing cross-`task_kind` or orphan-session double-counting across slices.
   - Under `automatic_capture == True`, only tasks with `capture_tier != CaptureTier.UNAVAILABLE` enter `obs_tl` (and non-`UNAVAILABLE` sessions enter `sl_obs`), as well as `gaps_h`, `compute_skill_loop`, and trend numerators/denominators.
   - Tasks with `CaptureTier.UNAVAILABLE` stay counted in `nt` (`denominator`), `unknown_outcome_count`, and `unavailable_count` (`nt - obs_t`) so partial or mixed capture neither hides unavailable tasks nor corrupts observed rates.
   - When `obs_t == 0` under `automatic_capture == True`, `PassiveSliceMetrics.status` becomes `UNKNOWN` (if `unk > 0`) or `UNAVAILABLE`, `claim_label` stays `ClaimLabel.UNAVAILABLE` (`"unavailable"`), and all rate/mean fields remain `None`. Top-level `PassiveSignalsQueryResult.status` reports `UNKNOWN` over `UNAVAILABLE` deterministically regardless of slice order whenever any non-`OK` condition dominates without an `OK` slice.
   - Similarly, `TrendBucket.claim_label` is `ClaimLabel.UNAVAILABLE` for empty periods having zero observed tasks, zero deliveries, and zero settled Jev invocations.

---

## 4. Typed Application Layer & Verbatim Canonical JSON Report Samples

All application outputs in [src/superbrain/application/sp6_report.py](../../src/superbrain/application/sp6_report.py) are frozen `@dataclass(slots=True)` DTOs (`MetricDictionaryReport`, `SkillUsageQueryResult`, `PassiveSignalsQueryResult`, `JevCostQueryResult`, `Sp6MetricsReport`) serializing deterministically via `superbrain.core.canonical.canonical_json` (`to_json()`). Each sample below is the **exact, un-omitted** `json.dumps(json.loads(...to_json()), indent=2, ensure_ascii=False)` rendering of the real oracle output (identical canonical keys and values, zero omitted fields or slices).

### Sample A: Skill Funnel (`funnel_retries_and_dups.json` via `query_skill_usage(parse_metrics_input(...)).to_json()`, identical to `build_sp6_metrics_report_from_dict(...).skill_usage.to_json()`)

```json
{
  "claim_label": "tương quan",
  "funnel_audit": {
    "blocked_no_longer_eligible_count": 0,
    "deduped_delivery_replay_count": 1,
    "deduped_receipt_replay_count": 1,
    "duplicate_read_ack_ignored_count": 1,
    "excluded_discover_count": 1,
    "explicit_served_count": 1,
    "invalid_read_ack_count": 1,
    "invalid_send_receipt_count": 0,
    "observed_without_read_ack_count": 0,
    "redacted_delivery_items_count": 2,
    "unattributed_local_digest_match_count": 0,
    "unverified_observed_count": 1,
    "unverified_send_attempt_count": 1
  },
  "pins": {
    "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
    "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
    "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
  },
  "slices": [
    {
      "blocked_no_longer_eligible_count": 0,
      "claim_label": "tương quan",
      "cross_harness_reuse_loads": 0,
      "cross_repo_reuse_loads": 0,
      "explicit_served_count": 1,
      "harness_id": "claude-code",
      "jev_selected": 2,
      "levels": {
        "agent_claimed": 2,
        "agent_claimed_tasks": 2,
        "observed": 1,
        "observed_tasks": 1,
        "read_ack": 1,
        "read_ack_tasks": 1,
        "selected": 4,
        "selected_tasks": 3,
        "served": 3,
        "served_only": 2,
        "served_only_tasks": 1,
        "served_tasks": 2
      },
      "meta": {
        "author_kind": "agent",
        "family_id": "fam-verify",
        "origin_harness_id": "claude-code",
        "origin_repo_id": "repo-alpha",
        "ref": {
          "digest": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "revision": 2,
          "revision_epoch": 1,
          "skill_id": "skill-verify"
        },
        "scope": "owner",
        "variant_id": "var-strict"
      },
      "os_name": "linux",
      "patches_after_read_ack": 0,
      "patches_without_read_ack": 0,
      "post_use_patch_rate": 0.0,
      "post_use_patch_status": "ok",
      "repo_id": "repo-alpha",
      "rules_selected": 2,
      "selector_breakdown": {
        "jev": 2,
        "rules": 2
      },
      "skill_ref": {
        "digest": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "revision": 2,
        "revision_epoch": 1,
        "skill_id": "skill-verify"
      },
      "unattributed_local_digest_match_count": 0,
      "variant_id": "var-strict"
    }
  ],
  "status": "ok"
}
```

### Sample B: Passive Missing Data & Disabled Capture (`passive_missing_capture_flags.json` via `query_passive_signals(parse_metrics_input(...)).to_json()`)

```json
{
  "claim_label": "tương quan",
  "comparability_reasons": [
    "capture_tier_differs_across_harnesses",
    "capture_gaps_asymmetric_across_harnesses"
  ],
  "cross_harness_comparability_warning": true,
  "pins": {
    "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
    "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
    "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
  },
  "slices": [
    {
      "automatic_capture_enabled": true,
      "claim_label": "tương quan",
      "coverage": {
        "capture_gaps_count": 0,
        "capture_gaps_estimated_events": 0,
        "capture_tier": "verified_host",
        "denominator": 3,
        "unavailable_count": 0,
        "unknown_count": 2
      },
      "handoffs": {
        "agent_updates_per_task": 0.6666666666666666,
        "constraint_proposals": 1,
        "no_agent_takeovers": 1,
        "staleness_mean_s": 15.0,
        "worker_refreshes_per_task": 0.6666666666666666
      },
      "harness_id": "claude-code",
      "manual_submission_enabled": true,
      "outcomes": {
        "failure_count": 0,
        "known_outcome_count": 1,
        "success_count": 1,
        "task_count": 3,
        "unknown_outcome_count": 2
      },
      "reason": "ok",
      "repeat_error_after_lesson_rate": 0.5,
      "repeat_error_known_tasks": 2,
      "repo_id": "repo-active",
      "sessions": {
        "duration_mean_ms": 5000.0,
        "duration_unavailable_count": 1,
        "session_count": 2,
        "tokens_mean": 1000.0,
        "tokens_unavailable_count": 0,
        "turns_mean": 6.0,
        "turns_unavailable_count": 1
      },
      "status": "ok",
      "task_kind": "bugfix",
      "time_to_green_mean_ms": 1200.0,
      "time_to_green_tasks": 1,
      "tool_calls_failed": 2,
      "tool_calls_success": 6,
      "tool_calls_unknown": 6,
      "tool_error_rate": 0.25,
      "user_correction_events": 1,
      "user_correction_rate": 0.3333333333333333
    },
    {
      "automatic_capture_enabled": true,
      "claim_label": "tương quan",
      "coverage": {
        "capture_gaps_count": 2,
        "capture_gaps_estimated_events": 5,
        "capture_tier": "unverified",
        "denominator": 1,
        "unavailable_count": 0,
        "unknown_count": 0
      },
      "handoffs": {
        "agent_updates_per_task": 0.0,
        "constraint_proposals": 0,
        "no_agent_takeovers": 0,
        "staleness_mean_s": null,
        "worker_refreshes_per_task": 0.0
      },
      "harness_id": "codex",
      "manual_submission_enabled": true,
      "outcomes": {
        "failure_count": 1,
        "known_outcome_count": 1,
        "success_count": 0,
        "task_count": 1,
        "unknown_outcome_count": 0
      },
      "reason": "ok",
      "repeat_error_after_lesson_rate": null,
      "repeat_error_known_tasks": 0,
      "repo_id": "repo-active",
      "sessions": {
        "duration_mean_ms": null,
        "duration_unavailable_count": 0,
        "session_count": 0,
        "tokens_mean": null,
        "tokens_unavailable_count": 0,
        "turns_mean": null,
        "turns_unavailable_count": 0
      },
      "status": "ok",
      "task_kind": "bugfix",
      "time_to_green_mean_ms": null,
      "time_to_green_tasks": 0,
      "tool_calls_failed": 1,
      "tool_calls_success": 3,
      "tool_calls_unknown": 0,
      "tool_error_rate": 0.25,
      "user_correction_events": 0,
      "user_correction_rate": 0.0
    },
    {
      "automatic_capture_enabled": false,
      "claim_label": "unavailable",
      "coverage": {
        "capture_gaps_count": 0,
        "capture_gaps_estimated_events": 0,
        "capture_tier": "unavailable",
        "denominator": 1,
        "unavailable_count": 1,
        "unknown_count": 1
      },
      "handoffs": {
        "agent_updates_per_task": null,
        "constraint_proposals": 0,
        "no_agent_takeovers": 0,
        "staleness_mean_s": null,
        "worker_refreshes_per_task": null
      },
      "harness_id": "claude-code",
      "manual_submission_enabled": true,
      "outcomes": {
        "failure_count": 0,
        "known_outcome_count": 0,
        "success_count": 0,
        "task_count": 1,
        "unknown_outcome_count": 1
      },
      "reason": "automatic_capture_disabled",
      "repeat_error_after_lesson_rate": null,
      "repeat_error_known_tasks": 0,
      "repo_id": "repo-disabled",
      "sessions": {
        "duration_mean_ms": null,
        "duration_unavailable_count": 1,
        "session_count": 1,
        "tokens_mean": null,
        "tokens_unavailable_count": 1,
        "turns_mean": null,
        "turns_unavailable_count": 1
      },
      "status": "unavailable",
      "task_kind": "bugfix",
      "time_to_green_mean_ms": null,
      "time_to_green_tasks": 0,
      "tool_calls_failed": 0,
      "tool_calls_success": 0,
      "tool_calls_unknown": 0,
      "tool_error_rate": null,
      "user_correction_events": 0,
      "user_correction_rate": null
    },
    {
      "automatic_capture_enabled": false,
      "claim_label": "unavailable",
      "coverage": {
        "capture_gaps_count": 0,
        "capture_gaps_estimated_events": 0,
        "capture_tier": "unavailable",
        "denominator": 1,
        "unavailable_count": 1,
        "unknown_count": 1
      },
      "handoffs": {
        "agent_updates_per_task": null,
        "constraint_proposals": 0,
        "no_agent_takeovers": 0,
        "staleness_mean_s": null,
        "worker_refreshes_per_task": null
      },
      "harness_id": "claude-code",
      "manual_submission_enabled": false,
      "outcomes": {
        "failure_count": 0,
        "known_outcome_count": 0,
        "success_count": 0,
        "task_count": 1,
        "unknown_outcome_count": 1
      },
      "reason": "repo_policy_missing",
      "repeat_error_after_lesson_rate": null,
      "repeat_error_known_tasks": 0,
      "repo_id": "repo-unlisted",
      "sessions": {
        "duration_mean_ms": null,
        "duration_unavailable_count": 0,
        "session_count": 0,
        "tokens_mean": null,
        "tokens_unavailable_count": 0,
        "turns_mean": null,
        "turns_unavailable_count": 0
      },
      "status": "unavailable",
      "task_kind": "bugfix",
      "time_to_green_mean_ms": null,
      "time_to_green_tasks": 0,
      "tool_calls_failed": 0,
      "tool_calls_success": 0,
      "tool_calls_unknown": 0,
      "tool_error_rate": null,
      "user_correction_events": 0,
      "user_correction_rate": null
    }
  ],
  "status": "ok"
}
```

### Sample C: Full `Sp6MetricsReport` (`jev_cost_approvals_durability.json` via `build_sp6_metrics_report_from_dict(...).to_json()`)

```json
{
  "approval_assurance": {
    "by_assurance": {
      "confirm_only": 1,
      "human_present": 0,
      "human_verified": 1,
      "key_authorization": 1
    },
    "by_channel": {
      "passkey_uv": 1,
      "ssh_key": 1,
      "ssh_sk": 0,
      "ssh_sk_verified": 0,
      "terminal": 1
    },
    "by_risk": {
      "high": 2,
      "low": 1
    },
    "confirm_only_count": 1,
    "high_risk_key_authorization_count": 1,
    "total_approvals": 3
  },
  "durability": {
    "active_tier": "process_crash_durable",
    "power_loss_claim_allowed": false,
    "reasons": [
      "windows_fsync_dir_unverified"
    ]
  },
  "jev_cost": {
    "pins": {
      "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
      "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
      "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
    },
    "status": "ok",
    "summary": {
      "conservative_total_exposure": "1.575",
      "cost_ceiling": "10",
      "invocation_count": 5,
      "known_cost": "0.425",
      "outcome_unknown_amount": "0.25",
      "outcome_unknown_count": 1,
      "price_drift_count": 1,
      "price_drift_ids_truncated": false,
      "price_drift_invocation_ids": [
        "inv-known-drift"
      ],
      "price_drift_warning": true,
      "reserved_amount": "0.4",
      "reserved_count": 1,
      "settled_count": 2,
      "skill_review_invocation_count": 1,
      "skill_review_unknown_cost_count": 0,
      "unknown_cost_count": 1,
      "unknown_cost_reserved_exposure": "0.5",
      "unreconciled_reservation_amount": "0.65",
      "unreconciled_reservation_count": 2,
      "unresolved_accounting_locks_count": 2
    }
  },
  "lesson_benefits": [
    {
      "ci_high": -0.1,
      "ci_low": -0.4,
      "claim_label": "nhân quả",
      "control_n": 35,
      "digest": "sha256:1010101010101010101010101010101010101010101010101010101010101010",
      "effect_estimate": -0.25,
      "failure_reasons": [],
      "lesson_id": "lesson-causal-pass",
      "quality_gates_passed": true,
      "revision": 1,
      "revision_epoch": 0,
      "status": "ok",
      "treatment_n": 38
    },
    {
      "ci_high": 0.0,
      "ci_low": -0.3,
      "claim_label": "tương quan",
      "control_n": 50,
      "digest": "sha256:3030303030303030303030303030303030303030303030303030303030303030",
      "effect_estimate": -0.15,
      "failure_reasons": [
        "arm_imbalance_srm"
      ],
      "lesson_id": "lesson-failed-gate",
      "quality_gates_passed": false,
      "revision": 1,
      "revision_epoch": 0,
      "status": "insufficient_data",
      "treatment_n": 50
    },
    {
      "ci_high": -0.05,
      "ci_low": -0.35,
      "claim_label": "tương quan",
      "control_n": 29,
      "digest": "sha256:2020202020202020202020202020202020202020202020202020202020202020",
      "effect_estimate": -0.2,
      "failure_reasons": [],
      "lesson_id": "lesson-small-n",
      "quality_gates_passed": true,
      "revision": 1,
      "revision_epoch": 0,
      "status": "insufficient_data",
      "treatment_n": 40
    }
  ],
  "lesson_benefits_status": "ok",
  "open_policy_decisions": [
    {
      "decision_id": "A-P1",
      "policy": "Deduplicate deliveries by (delivery_id, skill_ref) alongside task_id; exclude mode=discover and enforce 5-tuple work_ctx for unlinked claims and redactions.",
      "status": "locked_default",
      "topic": "Funnel unit & discover exclusion"
    },
    {
      "decision_id": "A-P2",
      "policy": "VERIFIED_HOST local files with non-empty resource_digests and not red_local without a matching MCP Delivery count only in unattributed_local_digest_match_count.",
      "status": "locked_default",
      "topic": "Local-file digest attribution"
    },
    {
      "decision_id": "A-P3",
      "policy": "Missing outcomes stay unknown; automatic_capture=false yields status=unavailable, never 0.",
      "status": "locked_default",
      "topic": "Missing outcomes & disabled capture"
    },
    {
      "decision_id": "A-P4",
      "policy": "Split known, unknown, unreconciled_reservation; default drift ratio 0.05 vs pinned price.",
      "status": "locked_default",
      "topic": "Jev cost split & price-drift tolerance"
    },
    {
      "decision_id": "A-P5",
      "policy": "Passive/funnel/skill-loop/trends stay 'tương quan'; 'nhân quả' requires multi_user, quality_gates_passed, no failure_reasons, finite estimate+CI (unavailable if missing), and n>=30 per arm.",
      "status": "locked_default",
      "topic": "Claim labeling threshold"
    },
    {
      "decision_id": "A-P6",
      "policy": "Sort period_id buckets; warn when capture_tier or capture_gaps differ across harnesses.",
      "status": "locked_default",
      "topic": "Trend windowing & cross-harness warning"
    }
  ],
  "passive_signals": {
    "claim_label": "tương quan",
    "comparability_reasons": [],
    "cross_harness_comparability_warning": false,
    "pins": {
      "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
      "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
      "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
    },
    "slices": [
      {
        "automatic_capture_enabled": true,
        "claim_label": "tương quan",
        "coverage": {
          "capture_gaps_count": 0,
          "capture_gaps_estimated_events": 0,
          "capture_tier": "verified_host",
          "denominator": 2,
          "unavailable_count": 0,
          "unknown_count": 1
        },
        "handoffs": {
          "agent_updates_per_task": 0.0,
          "constraint_proposals": 0,
          "no_agent_takeovers": 0,
          "staleness_mean_s": null,
          "worker_refreshes_per_task": 0.0
        },
        "harness_id": "claude-code",
        "manual_submission_enabled": true,
        "outcomes": {
          "failure_count": 0,
          "known_outcome_count": 1,
          "success_count": 1,
          "task_count": 2,
          "unknown_outcome_count": 1
        },
        "reason": "ok",
        "repeat_error_after_lesson_rate": null,
        "repeat_error_known_tasks": 0,
        "repo_id": "repo-alpha",
        "sessions": {
          "duration_mean_ms": null,
          "duration_unavailable_count": 0,
          "session_count": 0,
          "tokens_mean": null,
          "tokens_unavailable_count": 0,
          "turns_mean": null,
          "turns_unavailable_count": 0
        },
        "status": "ok",
        "task_kind": "review",
        "time_to_green_mean_ms": null,
        "time_to_green_tasks": 0,
        "tool_calls_failed": 1,
        "tool_calls_success": 7,
        "tool_calls_unknown": 0,
        "tool_error_rate": 0.125,
        "user_correction_events": 1,
        "user_correction_rate": 0.5
      }
    ],
    "status": "ok"
  },
  "pins": {
    "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
    "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
    "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
  },
  "skill_loop": {
    "agent_authored_count": 0,
    "agent_authored_rate": null,
    "authoring_status": "insufficient_data",
    "claim_label": "tương quan",
    "error_before_after": [],
    "material_task_count": 0,
    "rehearsal_fixture_count": 0,
    "rehearsal_native_failed": 0,
    "rehearsal_native_not_run": 0,
    "rehearsal_native_passed": 0,
    "rehearsal_total": 0,
    "review_authored_count": 0,
    "review_authored_rate": null,
    "unauthored_or_pending_count": 0
  },
  "skill_usage": {
    "claim_label": "tương quan",
    "funnel_audit": {
      "blocked_no_longer_eligible_count": 0,
      "deduped_delivery_replay_count": 0,
      "deduped_receipt_replay_count": 0,
      "duplicate_read_ack_ignored_count": 0,
      "excluded_discover_count": 0,
      "explicit_served_count": 0,
      "invalid_read_ack_count": 0,
      "invalid_send_receipt_count": 0,
      "observed_without_read_ack_count": 0,
      "redacted_delivery_items_count": 0,
      "unattributed_local_digest_match_count": 0,
      "unverified_observed_count": 0,
      "unverified_send_attempt_count": 0
    },
    "pins": {
      "base_commit": "ea38307d415a539d7c2194e62f6ecb25585cb760",
      "spec_path": "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md",
      "spec_sha256": "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
    },
    "slices": [
      {
        "blocked_no_longer_eligible_count": 0,
        "claim_label": "tương quan",
        "cross_harness_reuse_loads": null,
        "cross_repo_reuse_loads": null,
        "explicit_served_count": 0,
        "harness_id": "claude-code",
        "jev_selected": 1,
        "levels": {
          "agent_claimed": 0,
          "agent_claimed_tasks": 0,
          "observed": 0,
          "observed_tasks": 0,
          "read_ack": 1,
          "read_ack_tasks": 1,
          "selected": 2,
          "selected_tasks": 2,
          "served": 2,
          "served_only": 1,
          "served_only_tasks": 1,
          "served_tasks": 2
        },
        "meta": null,
        "os_name": "windows",
        "patches_after_read_ack": 0,
        "patches_without_read_ack": 0,
        "post_use_patch_rate": 0.0,
        "post_use_patch_status": "ok",
        "repo_id": "repo-alpha",
        "rules_selected": 1,
        "selector_breakdown": {
          "jev": 1,
          "rules": 1
        },
        "skill_ref": {
          "digest": "sha256:abababababababababababababababababababababababababababababababab",
          "revision": 1,
          "revision_epoch": 0,
          "skill_id": "skill-verify"
        },
        "unattributed_local_digest_match_count": 0,
        "variant_id": "unregistered"
      }
    ],
    "status": "ok"
  },
  "trends": [
    {
      "claim_label": "tương quan",
      "delivery_read_acks": 1,
      "jev_known_cost": "0.125",
      "jev_unreconciled_or_unknown": 0,
      "period_id": "2026-W48",
      "served_only": 0,
      "tasks_observed": 1,
      "tool_error_rate": 0.2,
      "unknown_outcomes": 0,
      "user_correction_rate": 0.0,
      "work_deliveries": 1
    },
    {
      "claim_label": "tương quan",
      "delivery_read_acks": 0,
      "jev_known_cost": "0.3",
      "jev_unreconciled_or_unknown": 3,
      "period_id": "2026-W49",
      "served_only": 1,
      "tasks_observed": 1,
      "tool_error_rate": 0.0,
      "unknown_outcomes": 1,
      "user_correction_rate": 1.0,
      "work_deliveries": 1
    }
  ],
  "trends_status": "ok"
}
```

---

## 5. Explicit SP3 / SP4 DTO Dependencies & Bridge

| Oracle Input (`Stream A`) | Locked Source DTOs Verified on `sp3_skill_loop` / `sp4_review_promotion` / `main` | Remaining Store / Stream Adapter Needed at Integration |
| --- | --- | --- |
| `SkillRef`, `SkillVersionMeta`, `SkillPatchEventRecord` | `sp3_skill_loop:src/superbrain/core/skills.py`: `SkillRef`, `SkillRefWire`, `SkillDraft`, `SkillPatch`, `SkillStoredResult`, `SkillPendingResult`, `SkillPinResult`, `SkillNotStoredPolicyResult` | Map store skill registry rows (`family_id`, `variant_id`, `scope`, `origin_repo_id`, `origin_harness_id`, `author_kind`) + restore `revision_epoch` into `SkillVersionMeta` |
| `SkillDeliveryRecord`, `SkillSendReceiptRecord`, `SkillReadAckRecord`, `AgentSkillClaimRecord`, `ObservedSkillUseRecord` | `sp3_skill_loop:src/superbrain/ports/continuity.py` (`ExposureEvidence`, `RecipientProfile`, `SessionRecord`), `main:src/superbrain/core/kernel.py` (`SelectorPath`, `ResourceDigest`) | Bind `prepare_task` delivery receipts, `get_artifact` `ServedReceipt`s, client `ReadAck`s, and `apply_task`/`capture_ingest` file-digest observations (`local_only_without_delivery`) into Stream A records; assign `SkillReadAckRecord.event_seq` and `SkillPatchEventRecord.event_seq` from a shared monotonic per-task/store sequence domain so `<` comparisons stay order-authoritative |
| `TaskObservationRecord`, `SessionTelemetryRecord` | `sp3_skill_loop:src/superbrain/ports/capture.py` (`CaptureEventRecord`, `ProducerCaptureGap`, `CaptureBatchAck`), `ports/continuity.py` (`SessionRecord`, `SessionSegmentRecord`, `ObservedSummary`, `ErrorSignatureSignal`, `TestRunSignal`, `TaskHandoffRecord`) | Aggregate capture events & `ProducerCaptureGap` per `task_id` / `session_ref`; join `SessionTelemetryRecord` by `task_id` for `task_kind` and `CaptureTier.UNAVAILABLE` filtering |
| `RepoObservationConfig` | `main:src/superbrain/core/_kernel_workspace.py` (`RepoFlags`) & `main:src/superbrain/application/privacy.py` (`filter_policy_for`, `PrivacyFilter`) (§14.2) | Project `RepoFlags` (`automatic_capture`, `manual_submission`, `provider_egress`) into `RepoObservationConfig` tuples before invoking oracle |
| `HandoffRehearsalRecord` | `sp3_skill_loop:src/superbrain/ports/continuity.py` (`ContinuityEventRow`, `TaskHandoffRecord`) | Record native vs fixture rehearsal outcome + `from_harness`/`to_harness` |
| `JevInvocationRecord` (`skill_review` + `jev`) | `main:src/superbrain/core/kernel.py` (`InvocationState`, re-exported from `_kernel_jobs.py`), `application/_reservation.py` (`ReservationTable`); `sp4_review_promotion:src/superbrain/ports/skill_review.py` (`ReviewHostReceipt`, `ReviewRunResult`, `ReviewProfileState`), `application/review_session.py` (`ReviewSession`) | Join Jev/review reservation ledger + pinned price table (`pinned_expected_amount`) + unresolved accounting lock count |
| `ApprovalAuditRecord` | `main:src/superbrain/core/_kernel_approval.py` (`ApprovalAction`, `ApprovalChannel`, `AssuranceLevel`, `RiskLevel`, `assurance_for`) | Export store approval audit log rows directly to `ApprovalAuditRecord` |
| `DurabilityObservation` | `main:src/superbrain/ports/os.py` (`DurabilityTier`, `DurabilityReport`), `main:src/superbrain/application/doctor.py` (`DoctorReport`, `format_doctor_text`) | Publish probed active `DurabilityTier` (`power_loss_durable` / `process_crash_durable` / `None`) + probe failure reasons |
| `LessonBenefitInput` | Stream B (`sp6` holdout simulator / store holdout evaluator) | Map SP6 Stream B holdout output `(lesson_id, revision_epoch, revision, digest, control_n, treatment_n, effect_estimate, ci_low, ci_high, quality_gates_passed, failure_reasons, deployment_mode=deployment_mode.value)` directly into oracle (only `deployment_mode == "multi_user"` unlocks `"nhân quả"`) |

---

## 6. Windows M3 Real-Usage Verification Bridge

When integrating Stream A with the SP6 storage adapter and CLI (`report` / `metrics` commands), Milestone **M3** (§15 & parallel dev plan) requires **real Windows end-to-end execution** (not purely synthetic mocks):

1. **Preconditions on host**: `doctor` (`DoctorReport`) verifies active `DurabilityTier` via `DurabilityReport` and records `power_loss_claim_allowed = (tier == power_loss_durable)`; if Windows `fsync` directory verification is unconfirmed, reports stay honestly on `process_crash_durable` or `unknown`.
2. **Real task & skill bar (`>= 3` real tasks, `>= 2` real skills)**:
   - Execute at least 3 real developer tasks across real repositories / harness sessions using non-mocked `prepare_task(mode="work")` -> `get_artifact` -> `read_ack` -> host file exposure capture -> `task` telemetry.
   - Verify at least 2 real skills advance through `selected` -> `served` -> `read_ack` -> `observed` (`verified_host`), with >= 1 cross-repo or post-use patch signal, plus >= 1 negative boundary check (a `served_only` read or unattributed local file matching digest without MCP delivery stays strictly out of `read_ack`/`observed`).
3. **Report honesty assertions during M3 signoff**:
   - All passive, funnel, skill-loop, and trend report sections print `claim_label = "tương quan"` cleanly in canonical JSON (or `"unavailable"` where capture is absent/disabled).
   - Any missing outcome, null session field, `CaptureTier.UNAVAILABLE` task, or disabled `automatic_capture` repo displays `unknown` / `unavailable` (`null`), never `0`.
   - Jev cost displays exact `Decimal` totals split across `known_cost`, `unknown_cost_reserved_exposure`, and `unreconciled_reservation_amount`, plus `price_drift_warning` if actual exceeds pinned price beyond `0.05`.
   - Approval distribution renders `ssh_key` high-risk count distinctly from `terminal` (`confirm_only`).

---

## 7. Open Policy Decisions

| Decision ID | Topic | Default Policy Implemented | Status |
| --- | --- | --- | --- |
| `A-P1` | Funnel denominator & unit | Primary delivery unit `(delivery_id, skill_ref)` paired with distinct `task_id` (`*_tasks`); `mode="discover"` excluded from all 5 levels and trend work counts (`excluded_discover_count`). Unlinked claims and context-level redactions (claims, explicit receipts, local observations, and patch attribution) are strictly scoped to 5-tuple `work_ctx` `(task_id, principal_id, repo_id, harness_id, os_name)` from `mode="work"` deliveries (`DISCOVER` and foreign contexts never suppress valid `WORK` evidence). | `locked_default` |
| `A-P2` | Local-file digest attribution | `VERIFIED_HOST` local files carrying non-empty sorted `resource_digests` and `not red_local` in that 5-tuple `work_ctx`—lacking a valid matching Delivery `ServedReceipt` (`delivery_id`, `task_id`, `principal_id`, `repo_id`, `harness_id`, `skill_ref`, sorted `resource_digests`)—NEVER count as `observed`; counted only in `unattributed_local_digest_match_count` (`not red_local` blocks fallback even if another delivery nominated the skill; fallback checks non-empty `resource_digests` and `CaptureTier.VERIFIED_HOST` rather than re-comparing registered skill version digests). | `locked_default` |
| `A-P3` | Missing outcomes, partial observations & disabled capture | Missing `observed_outcome` or `observation_completeness != complete` keeps terminal outcome explicit `unknown` (excluded from `known_outcome_count`/`success_count`/`failure_count`), while `observation_completeness == partial` with non-`unavailable` `capture_tier` still contributes observed non-terminal events (e.g., `user_correction_count`, `tool_calls`) to `obs_t`; `capture_tier == unavailable` is excluded from observed passive denominators (`obs_tl`) and session telemetry means (`sl_obs`); `automatic_capture == False`, missing repo policy, or zero observed tasks renders `claim_label = "unavailable"` and numeric rates `None`. | `locked_default` |
| `A-P4` | Jev cost split & price-drift ratio | Separate `known_cost`, `unknown_cost_count`/`reserved_exposure`, and `unreconciled_reservation` (`reserved + outcome_unknown`); default drift tolerance ratio `"0.05"` vs `pinned_expected_amount` (`> 0` when expected == `"0"`). `skill_review` counts tracked separately. | `locked_default` |
| `A-P5` | Causal vs correlational claim bar | Passive, funnel, skill-loop, and trend outputs stay `"tương quan"` (or `"unavailable"` when uncaptured); `"nhân quả"` permitted solely on `LessonBenefitInput` with `deployment_mode == "multi_user"`, `quality_gates_passed == True` AND `failure_reasons == ()` (both enforced in `__post_init__` and `_compute_lessons`, missing estimate+CI keeps `claim_label = "unavailable"`), `control_n >= 30`, `treatment_n >= 30`, and finite `effect_estimate` + `ci_low` + `ci_high` (`_compute_lessons` re-validates `__post_init__` on constructor-bypassed DTOs). | `locked_default` |
| `A-P6` | Trend bucketing & cross-harness warning | Sort caller-provided `period_id` buckets (`insufficient_data` when `< 2` periods; empty periods get `claim_label = "unavailable"`); trigger `cross_harness_comparability_warning` whenever active `capture_tier` sets or non-`UNAVAILABLE` `capture_gaps` presence differ across harnesses. | `locked_default` |

---

## 8. Positive / Negative Test Twin Inventory

Every negative invariant in [tests/domain/test_sp6_metrics_oracle.py](../../tests/domain/test_sp6_metrics_oracle.py) (`11` pytest cases, verifying all `13` `FunnelAuditCounts` fields incl. `observed_without_read_ack_count`, all `25` `METRIC_DICTIONARY` rows per-field, and `len(res.lesson_benefits) == len(le)`) plus Round-30..33 witnesses ([`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py), [`test_sp6_review_round31_ab.py`](../../tests/domain/test_sp6_review_round31_ab.py), [`test_sp6_review_round32_ab.py`](../../tests/domain/test_sp6_review_round32_ab.py), and [`test_sp6_review_round33_a.py`](../../tests/domain/test_sp6_review_round33_a.py) covering full `valid_acks[rid]` permutation invariance via `ack_rank_key`, full 10-field `METRIC_DICTIONARY` §2 + `get_metric_dictionary()` 10-key checks + duplicate `###` heading & nested JSON key rejection, same-`WorkCtx` vs foreign/`discover`/local fallback redaction across all 6 variants + `A-P2` full-string parity, per-task `error_signature` deduplication via `dict.fromkeys`, identical-envelope `WORK`+`PARTIAL` conflict propagation, and automated canonical JSON parity against §4 Samples A, B, and C; alongside isolated causal downgrades in [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py) & [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py)) is paired with its positive twin:

1. **Local file vs MCP delivery (`local_file_pin_restore_epochs.json`)**:
   - *Negative*: `local_only_without_delivery=True` and `delivery_id=None` with matching non-empty `resource_digests`, `CaptureTier.VERIFIED_HOST`, and `not red_local` -> `observed=0`, `selected=0`, `unattributed_local_digest_match_count=2` (while `red_local`, unverified tier, or empty digests increment `unverified_observed_count` instead).
   - *Positive*: Identical skill + `SKILL.md` digest delivered via `prepare_task` -> `ServedReceipt` -> `ReadAck` -> `verified_host` obs -> `observed=1`, `read_ack=1`.
2. **Delivery `ReadAck` vs `served_only` & `explicit` & `pending` (`funnel_retries_and_dups.json`)**:
   - *Negative*: Unacked receipt (`rcpt-2`, `rcpt-3`), `invalid_read_ack` digest mismatch (`ack-bad-digest`), `pending` (`rcpt-4-pend`), and `mode=discover` (`deliv-disc`) do NOT advance to `read_ack`; explicit reads (`rcpt-exp`) stay isolated in `explicit_served_count`.
   - *Positive*: `rcpt-1` + matching `ack-1` + `verified_host` `obs-1` advances `selected -> served -> read_ack -> observed`, while duplicate `ack-1-dup` is deduped cleanly.
3. **Pin change between two deliveries (`local_file_pin_restore_epochs.json`)**:
   - *Negative*: Delivery 2 blocked with `no_longer_eligible` (`pin_changed_between_deliveries`) stays `selected=2` without incrementing `served=1` (`blocked_no_longer_eligible_count=1`).
   - *Positive*: Delivery 1 (`r-pin-1`, `a-pin-1`) cleanly records `served=1`, `read_ack=1`.
4. **Restore epoch collision (`local_file_pin_restore_epochs.json`)**:
   - *Negative/Guard*: Same `(skill_id="skill-restored", revision=1)` at `revision_epoch=0` vs `revision_epoch=1` are never merged into one slice.
   - *Positive*: Distinct slices `(ep0, repo-alpha)` and `(ep1, repo-beta)` preserve separate digests, variants, cross-repo reuse, and post-use patch rates.
5. **Missing outcomes & disabled `automatic_capture` (`passive_missing_capture_flags.json`)**:
   - *Negative*: `observed_outcome=None`, `observation_completeness="partial"`, `tool_calls_unknown=6`, `automatic_capture=False`, unlisted repo, and all-unknown tool-calls slice stay `unknown`/`unavailable`/`None`, never `0` or `"no error"`.
   - *Positive*: Verified complete `task-a1` contributes to `success_count=1`, `tool_error_rate=0.25`, `turns_mean=6.0`.
6. **Durability & Causal Lesson Gate (`jev_cost_approvals_durability.json`)**:
   - *Negative*: `process_crash_durable` and `tier=None` yield `power_loss_claim_allowed=False`; isolated `control_n=29` (verified cleanly in [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103) with `quality_gates_passed=True`, `failure_reasons=()`), `deployment_mode="single_user"` (or omitted), or `quality_gates_passed=False` (e.g., upstream holdout `failure_reasons=["arm_imbalance_srm"]`, whereas `quality_gates_passed=True` with non-empty `failure_reasons` is rejected as `INVALID_INPUT`) downgrades lesson claim to `"tương quan"`.
   - *Positive*: `tier="power_loss_durable"` yields `power_loss_claim_allowed=True`; `deployment_mode="multi_user"`, `control_n=35, treatment_n=38, quality_gates_passed=True` yields `"nhân quả"`.
7. **Passive `CaptureTier.UNAVAILABLE` isolation & `PINNED_SPEC_SHA256` fence (`test_passive_and_trend_exclude_unavailable_capture_tasks`)**:
   - *Negative*: Under `automatic_capture=True`, mixed `(verified_host, unavailable)` excludes `unavailable` tasks/sessions from `obs_tl`/`sl_obs` rates (`user_correction_rate`, `tool_error_rate`, `time_to_green_mean_ms`, `handoffs`) and `gaps_h`; all-`unavailable` slices get `status="unknown"`, `claim_label="unavailable"`; empty trend periods get `claim_label="unavailable"`; mismatched `spec_sha256` raises `BrainError(ErrorCode.UNSUPPORTED_VERSION)`.
   - *Positive*: Matching `PINNED_SPEC_SHA256` parses cleanly and `verified_host` tasks/sessions compute observed rates without contamination from sibling `unavailable` records.

---

## 9. 11-Lens Self-Check (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Pure stateless computation + immutable frozen dataclasses; retries (`replayed=True`) and duplicate `ServedReceipt`/`ReadAck` dedup idempotently by ID/signature, failing closed on conflicting content; `served_only` stays distinct from `read_ack` if crash occurs between send and ack. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | Full 4-tuple `SkillRef(skill_id, revision_epoch, revision, digest)` keys all funnel slices, version metadata, and lesson evaluations; tested directly with epoch 0 vs epoch 1 same-`(skill_id, revision)` collision fixture. |
| 3 | Old binaries, old data, version fences | `fixed here` | `parse_metrics_input` enforces `(spec_path, spec_sha256, base_commit) == (PINNED_SPEC_PATH, PINNED_SPEC_SHA256, PINNED_BASE_COMMIT)`, failing closed with `BrainError(ErrorCode.UNSUPPORTED_VERSION, "spec pin mismatch")` on mismatched pins (`tests/domain/test_sp6_metrics_oracle.py`), while `SkillRef.revision_epoch` separates pre/post-restore artifacts cleanly. |
| 4 | Every path to the same invariant | `fixed here` | Applied delivery-level `(delivery_id, skill_ref)` dedup identically across funnel counts AND trend buckets; deduplicated duplicate `ReadAck`s using deterministic `ack_rank_key` (`event_seq` non-`None` before `None`, smallest `event_seq`, then smallest `ack_id`) across both patch credit and returned `valid_acks[rid]` (`calculator.py`, `_funnel_helpers.py`); enforced `not red_local` across local-digest fallback (blocking local fallback even when another delivery nominated the skill); enforced strict `ack.event_seq < patch.event_seq` in `patch_allowed_and_acked`; isolated `CaptureTier.UNAVAILABLE` consistently across `compute_passive`, `compute_skill_loop`, and `_compute_trends`; filtered `SessionTelemetryRecord` by `task_kind`; gated non-empty `resource_digests` on `SkillReadAckRecord`/`ObservedSkillUseRecord`; validated `Sequence`/element `item.__post_init__()` BEFORE `dedup_by_key` inside `_compute_lessons`; and isolated context-level redactions exclusively to 5-tuple `work_ctx` (excluding `DISCOVER` and foreign contexts across claims, explicit receipts, local observations, and patches). |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous deterministic computation with zero locks, threads, async tasks, or I/O (`_MAX_DIAGNOSTIC_IDS=32` caps drift diagnostic lists deterministically while retaining exact `price_drift_count`). |
| 6 | Authority, identity and scope | `fixed here` | `SkillSendReceiptRecord` and `ObservedSkillUseRecord` verify exact `(delivery_id, task_id, principal_id, repo_id, harness_id, os_name, skill_ref)` and `SkillReadAckRecord` binds exact `resource_digests` against nominated work deliveries; unlinked claims and context redactions match exact 5-tuple `work_ctx`; patch attribution enforces principal-bound `valid_nom_ctx_refs` and `(task_id, principal_id)` `ReadAck` matching (`patch_allowed_and_acked`, failing closed when `principal_id=None` across multiple slice principals); `ApprovalAuditRecord` enforces `assurance_for(channel) is assurance`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | `bool` rejected via `is_strict_int` / `type(x) is bool`; non-finite floats (`NaN`/`Inf`) and non-`Sequence`/element types rejected on construction AND pre-dedup in `_compute_lessons`; explicit JSON `null` on defaulted enum fields (`observation_completeness: null`), unknown top-level JSON keys, mismatched `spec_sha256` (`UNSUPPORTED_VERSION`), non-canonical decimals, and conflicting duplicates raise `BrainError`; `unknown` outcomes, tool calls, durability, empty trend periods, disabled `automatic_capture`, missing repo policies (`repo_policy_missing` -> `UNAVAILABLE` slice), `unavailable` capture tiers, multi-principal unattributed patches, and missing Jev actual costs never default to `0`/success or `"tương quan"`. |
| 8 | What actually left, and to whom | `holds` | `SkillDeliveryRecord.redacted_skill_ids` excluded from `nominated_skills` and tracked as count only; `SessionTelemetryRecord` carries SHA-256 `session_ref` only (never raw prompts or paths); `explicit` reads stay isolated from delivery funnel. |
| 9 | The world outside the daemon | `fixed here` | `VERIFIED_HOST` local files on disk with non-empty `resource_digests` without a matching MCP Delivery (`local_only_without_delivery=True`, `delivery_id=None`, foreign/unknown delivery, or digest mismatch) are blocked from `observed` and isolated into `unattributed_local_digest_match_count` (when `not red_local`) or routed to `unverified_observed_count` when suppressed by same-`WorkCtx` `WORK` redaction (`red_local`) or missing digests / unverified source (`test_sp6_review_round32_ab.py`, `test_sp6_review_round33_a.py`). |
| 10 | Evidence and oracles | `fixed here` | All 4 synthetic fixtures + `11` metrics oracle tests (checking all `13` audit keys, all `25` `METRIC_DICTIONARY` rows, and `len(lesson_benefits)`) + Round-15..33 witness suites ([`test_sp6_review_round30_ab.py`](../../tests/domain/test_sp6_review_round30_ab.py), [`test_sp6_review_round31_ab.py`](../../tests/domain/test_sp6_review_round31_ab.py), [`test_sp6_review_round32_ab.py`](../../tests/domain/test_sp6_review_round32_ab.py), and [`test_sp6_review_round33_a.py`](../../tests/domain/test_sp6_review_round33_a.py) verifying `valid_acks[rid]` permutation invariance with `ack_rank_key` earliest-`event_seq` + `ack_id` tie-breaks, full `10`-field `METRIC_DICTIONARY` §2 table & `get_metric_dictionary()` 10-key parity + duplicate `###`/Markdown-row/nested-JSON-key rejection, `is_redacted_in_work_ctx` & `red_local` 6-variant fallback isolation, per-task `error_signature` deduplication + `task_observed_outcomes` numerator `complete known outcomes (capture_tier != unavailable)`, `A-P2` full-string parity, identical-envelope `WORK`+`PARTIAL` conflict propagation, principal/receipt isolation, and automated full canonical JSON parity against Samples A, B, C; plus isolated `control_n=29` in [`test_r20_ab_p1_1_lesson_benefit_contradiction_and_fixture_durability`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103) & `round23_ab`) include positive/negative twins, permutation invariance, mixed `(verified_host, unavailable)` isolation, `PINNED_SPEC_SHA256` rejection, and mutation checks proving level conflation/default-zero bugs fail. |
| 11 | The document agrees with itself | `fixed here` | Every file link uses portable repo-relative paths; §1 lists `_funnel_helpers.py`; §2 summarizes all 25 `METRIC_DICTIONARY` 10-field entries verified programmatically across every column (incl. `task_observed_outcomes` `complete known outcomes (capture_tier != unavailable)`) in [`test_sp6_review_round32_ab.py`](../../tests/domain/test_sp6_review_round32_ab.py#L103-L172) & [`test_sp6_review_round33_a.py`](../../tests/domain/test_sp6_review_round33_a.py#L135-L231); Samples A, B, C embed exact canonical JSON verified programmatically against `sp6_report.py` inside [`test_sp6_review_round31_ab.py`](../../tests/domain/test_sp6_review_round31_ab.py#L165-L186); §5 DTO names and shared `event_seq` domain note match verified `main`, `sp3_skill_loop`, and `sp4_review_promotion` sources; §3/§7/§8/§9 and full-string `A-P2` (`not red_local` + `VERIFIED_HOST` + non-empty `resource_digests`) align uniformly across code, fixtures, Samples, ledger, and docs. |
