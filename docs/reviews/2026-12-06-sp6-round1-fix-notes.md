# SP6 Round-1 Review Remediation Fix Notes

- **Target Branch:** `sp6_parallel_work`
- **Baseline Integration Commit Reviewed in Round 1:** `26c28d5bf29838ce71d45eaf13e15993d13cc6bb` (42 SP6 files on top of `ea38307d415a539d7c2194e62f6ecb25585cb760`)
- **Methodology:** Per [skills/review-lens/SKILL.md](../../skills/review-lens/SKILL.md), each finding below states (1) the violated invariant without naming the reported witness scenario, (2) a sibling sweep across all entry points, stores, states, and doc clauses, and (3) a full 11-lens audit table over both the fix and newly introduced helper surface.

---

## P1-1 — Post-Sign Pre-Publish Quarantine & Rights Revocation Over Filtered Bytes

### 1. Invariant
Every content-blocking policy rule (quarantine and rights withdrawal) enforced against transformed outbound artifact bytes during staging must be re-enforced against those same post-filter bytes immediately prior to commit and emission, and against historical export mappings during revocation calculation.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py):
  - `_stage_one_candidate`: already checked `f_digest in policy.quarantined_digests` (`RejectCode.RESOURCE_QUARANTINED`); extended to also check `f_digest in policy.revoked_rights_digests` (`RejectCode.RIGHTS_DISALLOWED`).
  - `verify_pre_publish`: previously checked only `res.source_digest` via `_verify_candidate_eligibility`; fixed to check `cur_f_digest` against BOTH `policy.quarantined_digests` (`RejectCode.RESOURCE_QUARANTINED`) and `policy.revoked_rights_digests` (`RejectCode.RIGHTS_DISALLOWED`) before export intent commit or `emit_fn`.
  - `_verify_approval_binding`: checked immutable digests/bytes against approval; holds.
- [`src/superbrain/domain/improvement/public_bundle/revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py):
  - `is_skill_or_resource_blocked`: checks pre-filter `source_digest` and `skill_ref`; holds when paired with `verify_pre_publish`'s `cur_f_digest` checks.
  - `find_affected_public_ids_for_resource`: already scanned `(m.source_resource_digest, m.filtered_digest)`; holds.
  - `_select_revocation_for_skill`: already checked `m.filtered_digest in policy.quarantined_digests`; extended so `revoked_rights_digests` is likewise checked across BOTH `m.source_resource_digest` and `m.filtered_digest`.
  - `_reconcile_manifest_entry`: records `(r.bundle_path, r.sha256, r.sha256)` when `known_records` is omitted; both filtered-digest quarantine and filtered-digest rights revocation fire identically on reconciled entries.
- [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py):
  - `stage_public_bundle_for_approval`, `publish_public_bundle_checked`, `inspect_public_bundle_readiness`: all delegate to `stage_public_bundle` / `publish_approved_bundle` (`verify_pre_publish`); hold.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Filtered-digest quarantine/revocation runs in `verify_pre_publish` strictly before `commit_export_intent` and `emit_fn`; failed check writes no `MAYBE_EXPORTED` intent. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | `_select_revocation_for_skill` and `restore_policy_store` preserve `quarantined_digests` and `revoked_rights_digests` across `source_resource_digest` and `filtered_digest` on restore/reconcile. |
| 3 | Old binaries, old data, version fences | `not applicable` | Policy, lock, manifest, and archive schema versions are unchanged (`v1`); no retained record format changed. |
| 4 | Every path to the same invariant | `fixed here` | Both `_stage_one_candidate` and `verify_pre_publish`, plus `_select_revocation_for_skill`, now check both `source_digest` and `filtered_digest` against both `quarantined_digests` and `revoked_rights_digests`. |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous deterministic evaluation with zero threads or shared locks. |
| 6 | Authority, identity and scope | `holds` | Approval binds exact `approval_resource_digests` (filtered digests + manifest digest) alongside source `SkillRef`s. |
| 7 | Fail closed at limits and on the unknown | `holds` | Matches fail closed with `RejectCode.RESOURCE_QUARANTINED` / `RejectCode.RIGHTS_DISALLOWED`; `emit_fn` is never invoked. |
| 8 | What actually left, and to whom | `holds` | Quarantined or rights-revoked filtered bytes are blocked before `emit_fn`. |
| 9 | The world outside the daemon | `holds` | Live `MainStoreSkillSnapshot` + re-filtered `cur_f` are re-hashed (`cur_f_digest`) immediately prior to emit. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p1_1_post_sign_filtered_digest_quarantine_and_rights_revocation` verifying post-sign `filtered_digest` quarantine, rights revocation, `emit_fn` non-call, post-publish revocation, and clean positive twin. |
| 11 | The document agrees with itself | `holds` | [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) and [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) record dual source/filtered digest enforcement. |

---

## P1-2 — Outbound Public Manifest Metadata & Path Privacy Filtering

### 1. Invariant
Every free-text field, path, identifier, and resource body serialized into an outbound bundle archive must satisfy both the static internal-reference scanner and the full privacy filter (high-entropy tokens, blocked paths, URL userinfo, and sensitive keys/patterns) across every readiness, staging, and publish entry point.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) *(extracted helper)*:
  - Hosts `make_privacy_public_filter` and adds `assert_archive_privacy_clean(archive, filter_policy)`: validates `PUBLIC_MANIFEST_VERSION` / `PUBLIC_ARCHIVE_VERSION`, scans manifest free-text fields (`summary`, `attribution`, `public_name`, `bundle_license`, `license_spdx`), decomposes `PublicSkillId` into `("public_name", "bundle_digest")` (`sha256:<64hex>` exempt while `public_name` stays checked), checks `"/"`-split segments of `target_destination` & `bundle_path` under full `FilterPolicy` (entropy ON), checks unsplit `target_destination` / `bundle_path` / timestamps under `PrivacyFilter` pattern & blocked-path rules (without false-positiving benign compound paths like `github.com/superbrain-public/skills`), and re-scans every file body in `archive.files`.
- [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py):
  - Wired `assert_archive_privacy_clean(archive, filter_policy)` into `inspect_public_bundle_readiness`, `stage_public_bundle_for_approval`, and `publish_public_bundle_checked` (before `publish_approved_bundle` -> `commit_export_intent` / `emit_fn`).
  - `query_revocation_ledger` / `reconcile_public_bundle_history`: internal policy/reconciliation operations over already-validated manifests (`_match_known_records` passes `make_privacy_public_filter`); checked fine.
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Extracted from `exporter.py` and broadened `_SECRET_VALUE_RE` URL userinfo matching from `https?://` to arbitrary `[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/?#]+:[^\s@/?#]+@` (`ssh://`, `ftp://`, `postgres://`, etc.) so direct domain calls (`stage_public_bundle`, `verify_pre_publish`) catch non-HTTP URL credentials as well.
  - Note: Shannon high-entropy and SP1 `DEFAULT_BLOCKED_PATH_PATTERNS` live intentionally in SP1 `application/privacy.py` (`domain/` cannot import `application/` per layer contracts), while every application publish/stage/readiness boundary invokes SP1 `PrivacyFilter` over the complete outbound archive.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | `publish_public_bundle_checked` calls `assert_archive_privacy_clean` strictly before `commit_export_intent` or `emit_fn`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless pure privacy inspection over outbound `PublicBundleArchive` values. |
| 3 | Old binaries, old data, version fences | `holds` | Enforces exact `PUBLIC_MANIFEST_VERSION` and `PUBLIC_ARCHIVE_VERSION` equality before scan. |
| 4 | Every path to the same invariant | `fixed here` | Enforced consistently across `inspect_public_bundle_readiness`, `stage_public_bundle_for_approval`, `publish_public_bundle_checked` (application `PrivacyFilter`), AND `stage_public_bundle` / `verify_pre_publish` (`_leak_scan` broadened URL userinfo). |
| 5 | Concurrency, shutdown and cutoffs | `holds` | SP1 `PrivacyFilter` enforces bounded `MAX_DEPTH`, `MAX_TEXT_BYTES`, `MAX_TOTAL_BYTES`, and linear-time regexes. |
| 6 | Authority, identity and scope | `holds` | No internal `skill_id`, `owner_id`, `repo_id`, or `revision_epoch` enters outbound metadata; `PublicSkillId` is checked without exempting `public_name`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Any redaction, stripped key, non-UTF-8 byte sequence, size limit overflow, or schema mismatch raises `PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED)`. |
| 8 | What actually left, and to whom | `fixed here` | Every outbound manifest metadata field (`summary`, `attribution`, `target_destination`, `bundle_path`, `public_name`) and file byte array is scanned immediately before publish. |
| 9 | The world outside the daemon | `holds` | Rejects external leakage of local host paths (`.env`, `.aws/credentials`, `id_rsa`, `C:\...`), credentials, and high-entropy secrets. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p1_2_manifest_metadata_leak_fail_closed` verifying `.env`, `sk-...`, `ssh://user:pass@`, `.aws/credentials`, and high-entropy secrets fail readiness, staging, and checked publish (`emit_fn` uncalled), paired with clean positive twin. |
| 11 | The document agrees with itself | `holds` | [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) states UTF-8 + `PrivacyFilter` + leak-free manifest contract. |

---

## P1-3 — Channel-Derived Evidence Proof Enforcement & Preference Eligibility Gating

### 1. Invariant
Server-classified tool-observed evidence must unconditionally satisfy execution proof predicates regardless of claimed `claim_type`, and user-confirmed preference evidence must only qualify for low-risk static guidance updates without executable, external-block, or command-reference targets.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/proposal_gen/_evidence.py`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py) *(extracted helper)* & [`src/superbrain/domain/improvement/proposal_gen/generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py):
  - `verify_evidence_for_request` now accepts explicit `channel` from `evaluate_proposal_generation` (using `_default_channel` fallback if omitted).
  - Computes `has_high_target = any(t.outside_guidance_block or t.executable or t.command_reference for t in request.targets)` and `preference_allowed = request.component in (ComponentId.C1, ComponentId.C4) and eff_channel is DeliveryChannel.STATIC and not has_high_target`.
  - For `EvidenceSource.TOOL_OBSERVED`: rejects `ClaimType.PREFERENCE` when `not preference_allowed`, AND unconditionally enforces failure-before-fix (`_FAILURE_FIX_SIGNALS`) and `check_passed_after_fix and command_matched` regardless of `claim_type` (`TECHNICAL` vs `PREFERENCE`).
  - For `EvidenceSource.USER_CONFIRMED`: requires `allow_agent_reported` OR (`item.claim_type is ClaimType.PREFERENCE and policy.allow_user_confirmed_for_guidance and preference_allowed`), rejecting `C2`/`C5`/`C6`/`C7`/`C8`, `C4` dynamic, `PREFERENCE` with high-risk target flags, and `TECHNICAL` `USER_CONFIRMED` uniformly with `REJECT_INSUFFICIENT_EVIDENCE`.
- Checked sibling bypass paths (`C3` `BYPASS_NO_PROPOSAL`, `C4` dynamic, `C6` skill paths):
  - `evaluate_proposal_generation`: checks component/channel/scope matrix first, then passes resolved `channel` into `verify_evidence_for_request`; `C3` still reaches bypass only after passing `verify_evidence_for_request`; `C6` (`ComponentId.C6`) can never satisfy `preference_allowed`.
  - `src/superbrain/domain/improvement/proposal_gen/oracle.py` & `src/superbrain/application/sp6_proposals.py`: call `evaluate_proposal_generation` directly; hold.
  - Fixtures `valid_and_evidence_cases.json` / `drift_and_q25_cases.json`: all 61 existing cases re-verified green.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Generate-phase evaluation mutates zero checkout/store state. |
| 2 | Restore, rollback and migration rewind state | `holds` | Evidence items belong to current request evaluation and carry no persistent epoch state. |
| 3 | Old binaries, old data, version fences | `holds` | Existing `eligibility_matrix` and `SUPPORTED_RISK_POLICY_VERSIONS` fences hold unchanged. |
| 4 | Every path to the same invariant | `fixed here` | Both `TOOL_OBSERVED` and `USER_CONFIRMED` share the exact `preference_allowed` predicate (`C1`/`C4`, static channel, zero high-risk target flags), and `TOOL_OBSERVED` proof predicates run unconditionally across all `ClaimType` values. |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous request evaluation without locks or background workers. |
| 6 | Authority, identity and scope | `fixed here` | Prevents client-supplied `ClaimType.PREFERENCE` from bypassing technical proof checks on `C2`/`C5`/`C6`/`C7`/`C8` or high-risk `C1`/`C4`, and blocks `USER_CONFIRMED` on high-risk targets (`outside_guidance_block`, `executable`, `command_reference`) and dynamic `C4`. |
| 7 | Fail closed at limits and on the unknown | `holds` | Unrecognized/insufficient evidence returns `REJECT_INSUFFICIENT_EVIDENCE` and issues no `ApprovalMessage`. |
| 8 | What actually left, and to whom | `holds` | Emits only static allowlisted error reasons (`preference_claim_disallowed_for_technical_or_high_risk`, `user_confirmed_insufficient_for_technical_or_high_risk`). |
| 9 | The world outside the daemon | `holds` | Requires `verified_host` + `native_host_receipt_id` for `TOOL_OBSERVED` and `receipt_verified` + `approval_receipt_id` for `USER_CONFIRMED`. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p1_3_c2_and_preference_evidence_fail_closed` verifying `C2` `TOOL_OBSERVED` `PREFERENCE` / unproved rejections, high-risk target flag rejections, and `C4` dynamic rejection alongside `C1`/`C2` positive twins. |
| 11 | The document agrees with itself | `holds` | Aligns code behavior with `DEC-SP6-P02` (`sp6-change-proposal-oracle.md`, `sp6-handover-ledger.md`) and `generator`'s error code `"user_confirmed_insufficient_for_technical_or_high_risk"`. |

---

## P1-4 — Holdout Batch Pipeline Violation Aggregation & `EXCLUDED_ALWAYS_SHOW` Classification Integrity

### 1. Invariant
Every pipeline integrity violation detected at the observation, per-task normalization, or per-lesson evaluation stage must propagate to the batch violation report, and non-excluded eligible candidates must never be silently diverted out of ITT denominators into the always-show excluded bucket.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/holdout/_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py) *(extracted helper)* & [`src/superbrain/domain/measurement/holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py):
  - `_evaluate_lesson_preliminary`: now returns `lesson_viols` (`mixed_policy_versions`, `heterogeneous_or_invalid_propensity`) alongside `(eval_row, raw_p)`.
  - `evaluate_holdout_batch`: maintains `all_batch_violations: set[str]` seeded with observation/batch `pipeline_violations` (`mixed_task_policy_modes`, `option_i_multiple_lessons_in_task`), and updates it with EVERY `normalize_task_trial` `row_viols` (`inconsistent_task_assignment`, `inconsistent_task_propensity`, `holdout_item_delivered`, `show_item_not_delivered`, `conflicting_task_outcomes`) and EVERY `_evaluate_lesson_preliminary` `lesson_viols`.
  - `classify_observation`: in the `EXCLUDED_ALWAYS_SHOW` branch, `WORK` items with `not obs.is_excluded and obs.candidate_kind is not CandidateKind.HANDOFF` now emit `"unexcluded_item_in_excluded_arm"` (and `"skill_in_excluded_arm"` when `CandidateKind.SKILL`). Checked sibling branches:
    - `discover`: already flags `"unexpected_discover_arm_in_work"` / `"discover_mode_in_denominator_or_held_out"`.
    - `skill`: already flags `"skill_wrong_arm"`, `"non_skill_in_skill_arm"`, `"skill_held_out_in_rev17"`, `"skill_in_denominator_in_rev17"`.
    - `inactive`: `HoldoutArm.INELIGIBLE_INACTIVE` validly isolates inactive items (lessons, skills, or excluded items) with `delivered=False, in_denominator=False` per `CandidateAssignment` invariants (`models.py:352`).
- [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py): `_non_eligible_assignment` routes only `candidate.is_never_held_out` (`exclusion_reason != NONE or HANDOFF`) into `EXCLUDED_ALWAYS_SHOW`; holds.
- [`src/superbrain/application/sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py): exposes `batch.pipeline_violations` verbatim on `HoldoutStudyReportDto`; holds.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Multi-delivery order-independent task merging handles partial retries cleanly and rejects conflicting outcomes. |
| 2 | Restore, rollback and migration rewind state | `holds` | Groups by full 4-tuple `LessonRef(lesson_id, revision_epoch, revision, digest)`. |
| 3 | Old binaries, old data, version fences | `holds` | `mixed_policy_versions` propagates cleanly into both `pipeline_assignment_invalid` gate and `batch.pipeline_violations`. |
| 4 | Every path to the same invariant | `fixed here` | Batch-level `pipeline_violations` now matches per-lesson `pipeline_has_valid_assignments`, closing drop gaps between `classify_observation`, `normalize_task_trial`, and `_evaluate_lesson_preliminary`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Deterministic pure functional evaluation. |
| 6 | Authority, identity and scope | `holds` | Enforces §12.2 rev 17 exclusion of `c6` skills (`SKILL`), handoffs, and discover requests from ITT denominators. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Unexcluded `LESSON`/`SKILL` items stamped `EXCLUDED_ALWAYS_SHOW` fail closed (`unexcluded_item_in_excluded_arm`, `skill_in_excluded_arm`) instead of silently disappearing into excluded counts. |
| 8 | What actually left, and to whom | `holds` | No raw user payload fields exist in batch violation codes. |
| 9 | The world outside the daemon | `holds` | Primary ITT vs `ExposureEvidence` (`read_ack` / `served_only` / `unknown`) separation preserved. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p1_4_holdout_batch_pipeline_violations_propagated` testing all 5 negative violation paths + clean positive twin. |
| 11 | The document agrees with itself | `holds` | `HoldoutBatchEvaluation.pipeline_violations` in code matches [`sp6-holdout-design.md`](../design/sp6-holdout-design.md). |

---

## P2-1 — Stream A Ghost Slices, Orphan Session Double-Counting & Domain Spec-Pin Fence

### 1. Invariant
Metrics aggregation must only materialize usage slices for valid or explicitly permitted evidence records, must partition orphan session telemetry into a single dedicated bucket so sessions are never multiplied across unrelated slices, and must enforce identical spec-pin version fences at both domain and application entry points.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/metrics/calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py):
  - `compute_funnel` (receipts loop): removed eager `a = acc[_sk(...)]`; now creates/updates slice only when valid `ReadMode.EXPLICIT + SERVED_ONLY`, `SendStatus.NO_LONGER_ELIGIBLE`, or validated delivery `SERVED_ONLY`. Invalid receipts and `PENDING`/`UNKNOWN` attempts increment audit counters (`inv_r`, `unv_s`) without creating ghost slices.
  - `compute_funnel` (`observed_skill_uses` loop): creates `acc[skey]` only inside `if not matched:` (`local_match`) or `else:` (`VERIFIED_HOST`); unverified matched observations increment `unv_o` without emitting ghost slices. Checked sibling funnel loops: `agent_claims` (`if c.delivery_id is None or ok_deliv:`) already guarded invalid delivery-bound claims; `skill_patches` intentionally tracks patches without ReadAck (`p_no`).
  - `compute_passive`: `s_grp` now groups sessions by `(s.repo_id, s.harness_id, tasks_by_id[s.task_id].task_kind if s.task_id in tasks_by_id else "unknown")` and includes `set(s_grp)` in `keys`, so orphan sessions land once in `task_kind="unknown"` instead of matching every `task_kind` slice.
- [`src/superbrain/domain/measurement/metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py), [`__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py), and [`src/superbrain/application/sp6_report.py`](../../src/superbrain/application/sp6_report.py):
  - Defined canonical `PINNED_SPEC_PATH`, `PINNED_SPEC_SHA256`, `PINNED_BASE_COMMIT` in `metrics/models.py`, re-exported via `metrics/__init__.py`, and aliased in `sp6_report.py`.
  - Both `MetricsOracleInput.__post_init__` (domain layer) and `parse_metrics_input` (application layer) enforce exact equality across all 3 pin fields (`ErrorCode.UNSUPPORTED_VERSION`, `"spec pin mismatch"`). Note: direct callers passing typed inputs into `compute_metrics_oracle`, `build_sp6_metrics_report`, `query_skill_usage`, `query_passive_signals`, or `query_jev_cost` can no longer bypass the version fence.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Deduplication by deterministic IDs (`delivery_id`, `served_receipt_id`, `ack_id`, `session_ref`, `invocation_id`) remains permutation-invariant. |
| 2 | Restore, rollback and migration rewind state | `holds` | Full 4-tuple `SkillRef` slicing remains intact across epochs. |
| 3 | Old binaries, old data, version fences | `fixed here` | Enforced `(spec_path, spec_sha256, base_commit)` version fence inside `MetricsOracleInput.__post_init__` as well as `parse_metrics_input`. |
| 4 | Every path to the same invariant | `fixed here` | Eliminated ghost slice creation across invalid receipts & unverified observations, eliminated multi-`task_kind` orphan session duplication, and unified version fences across JSON parser and typed dataclasses. |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous single-pass aggregation. |
| 6 | Authority, identity and scope | `holds` | Cross-OS / cross-principal / cross-repo receipts are rejected cleanly into `invalid_send_receipt_count` without creating forged OS slices. |
| 7 | Fail closed at limits and on the unknown | `holds` | Orphan sessions stay isolated under `task_kind="unknown"` (`claim_label="unavailable"` when `obs_t == 0`); bad pins raise `ErrorCode.UNSUPPORTED_VERSION`. |
| 8 | What actually left, and to whom | `holds` | Session telemetry carries SHA-256 `session_ref` only. |
| 9 | The world outside the daemon | `holds` | Local matches stay separated from delivery-bound `VERIFIED_HOST` observations. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p2_1_ghost_slices_orphan_sessions_and_domain_pins` verifying zero ghost slices, non-duplicated `"unknown"` orphan session slice, typed pin rejection, and positive twins. |
| 11 | The document agrees with itself | `fixed here` | Updated §3.3 and §3.4 in [`docs/design/sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) to match `MetricsOracleInput` 3-pin check and `"unknown"` orphan grouping. |

---

## P2-2 — Stream B Interleaved Carryover Window Direction & `D-H7` Secondary Diagnostics

### 1. Invariant
Sequence-window carryover detection must inspect strictly preceding deliveries (`prior_shown < task_seq`), and validated secondary diagnostic flags (`repeat_error`, `user_correction`) must flow end-to-end from trial ingestion through task normalization and lesson evaluation to typed application DTOs.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py):
  - Changed `_lesson_shown_seqs` from `tuple[int | None, int | None]` to `dict[tuple[tuple[str, str, str], LessonRef], set[int]]`.
  - Fixed `_has_cooldown_carryover`: `prior_shown = max((s for s in seqs if s < task_seq), default=None); return prior_shown is not None and 0 < (task_seq - prior_shown) <= cooldown`.
  - Checked `_assign_option_i`, `_assign_option_ii`, `_finalize_work_record`, and `simulate_trial_observations`: all call `_has_cooldown_carryover` and append `task_seq` via the same shared set.
- [`src/superbrain/domain/measurement/holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`__init__.py`](../../src/superbrain/domain/measurement/holdout/__init__.py), [`src/superbrain/application/sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py):
  - Added `SecondaryDiagnostics` (`show_repeat_error_known`, `show_repeat_error_rate`, `holdout_repeat_error_known`, `holdout_repeat_error_rate`, `show_user_correction_known`, `show_user_correction_rate`, `holdout_user_correction_known`, `holdout_user_correction_rate`) on `LessonHoldoutEvaluation`, exported via `holdout/__init__.py`, and mirrored as `SecondaryDiagnosticsDto` on `LessonHoldoutReportDto`.
  - `_classify._merge_opt_bool` surfaces conflicting per-task secondary flags via `"conflicting_task_outcomes"`.
- [`tests/domain/test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py):
  - Updated `_parse_observation` to parse `repeat_error` and `user_correction` booleans from fixture JSON rows.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Idempotent Delivery replays for a prior task return the exact original cached assignment record (`_idempotency`). |
| 2 | Restore, rollback and migration rewind state | `holds` | `_lesson_shown_seqs` keys on `(checkout_key, full_LessonRef)` including `revision_epoch`. |
| 3 | Old binaries, old data, version fences | `not applicable` | `SecondaryDiagnosticsDto` adds pure read fields from existing optional model fields (`repeat_error`, `user_correction`). |
| 4 | Every path to the same invariant | `fixed here` | Both Option (i) and Option (ii) simulation paths share the fixed `_has_cooldown_carryover`; both domain and application DTO layers expose `SecondaryDiagnostics`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Cooldown window `0 < (task_seq - prior_shown) <= cooldown` strictly rejects future/later task sequences (`prior_shown >= task_seq`) and retains full history when interleaved earlier tasks re-deliver. |
| 6 | Authority, identity and scope | `holds` | Cooldown keys remain isolated by `(principal_id, repo_id, checkout_id)` (`_checkout_and_task_seq`). |
| 7 | Fail closed at limits and on the unknown | `holds` | Conflicting `repeat_error`/`user_correction` flags across deliveries trigger `"conflicting_task_outcomes"`; absent flags return `(0, None)` rates (never `0.0`). |
| 8 | What actually left, and to whom | `holds` | `SecondaryDiagnostics` exposes aggregate per-arm counts and rates only. |
| 9 | The world outside the daemon | `holds` | Deterministic per-seed assignment ordering preserved. |
| 10 | Evidence and oracles | `fixed here` | Added `test_p2_2_carryover_interleaved_and_secondary_diagnostics` testing interleaved `task-2 -> task-3 -> task-4 -> task-2 -> task-5`, non-null arm rates, and conflicting secondary flags. |
| 11 | The document agrees with itself | `holds` | Matches `D-H5` (`carryover_cooldown_tasks`) and `D-H7` (`repeat_error` & `user_correction` secondary diagnostics) in [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) and [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md). |

---

## P2-3 — Cross-Stream Expiry Boundaries, Approval Strictness, Matrix Conflicts, Non-UTF-8 & Parity

### 1. Invariant
Approval expiry boundaries (`now >= expires_at`), metadata completeness, high-risk action classifications, conflicting rights entries, UTF-8 encoding mandates, design docs, and fixtures must agree identically across all SP6 streams without silent fallbacks or partial equality checks.

### 2. Sibling Sweep
- **Stream D** ([`src/superbrain/domain/improvement/proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py)):
  - Unified expiry checks in `approve_proposal` and `apply_proposal` to `now >= expires_at` (matching `public_bundle/exporter.py:337`, `public_bundle/revocation.py:458`, and `maintenance.py:283`); updated `evaluate_end_to_end_oracle` default timestamp to `expires_at - timedelta(seconds=1)`.
  - `apply_proposal` now accepts `apply_channel` and `apply_signer_id`, and fails closed when `apply_approval` is provided if `now`, `consumed_nonces`, or `apply_channel` is missing (`apply_approval_metadata_required`), if `apply_channel not in allowed` (`channel_forbidden_for_risk_or_layer2`), or if non-terminal channel lacks `apply_signer_id` (`signer_id_required`).
  - Checked [`tests/fixtures/sp6/proposal_gen/eligibility_matrix.json`](../../tests/fixtures/sp6/proposal_gen/eligibility_matrix.json) & [`tests/domain/test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py): aligned `c6-dynamic-script-activate` `"scope": "project|owner"`, `c6-dynamic-promote-owner` `"component_name": "skill (promote to owner)"`, and `c8-static-plugin-hook-mcp` `".codex/config.toml"`, and upgraded `test_spec_pin_doc_alignment_and_canonical_matrix_dto` to verify all 10 row attributes verbatim (plus trimmed `test_sp6_proposal_oracle.py` to 497 lines `<= 500`).
- **Stream A** ([`src/superbrain/domain/measurement/metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py), [`tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`docs/design/sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md)):
  - Added `_chk(self.action not in _ka.ALWAYS_HIGH_ACTIONS or self.risk_level is _ka.RiskLevel.HIGH)` in `ApprovalAuditRecord.__post_init__`.
  - Fixed `app-passkey` (`action="skill_publish"`) in `jev_cost_approvals_durability.json` from `"low"` to `"high"`, regenerated Sample C JSON (`"by_risk": {"high": 2, "low": 1}`), and refined `A-P3` wording in `sp6-metrics-report-oracle.md:784` to accurately distinguish `ObservationCompleteness.PARTIAL` (observed non-terminal events included in `obs_t`, terminal outcome excluded) from `CaptureTier.UNAVAILABLE` (excluded from `obs_tl`/`sl_obs`).
- **Stream C** ([`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), [`src/superbrain/domain/improvement/public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py)):
  - `build_rights_matrix`: now raises `BrainError(ErrorCode.INVALID_INPUT, "conflicting rights matrix entry")` when two records with identical `resource_digest` disagree (identical duplicates remain idempotent). Checked sibling dict builders (`_apply`, `stage_public_bundle`, `revocation`): `stage_public_bundle` already rejects duplicate `public_name`/`skill_ref` via `RejectCode.INVALID_SCOPE`; `commit_export_intent` already rejects duplicate `export_id` via `IDEMPOTENCY_CONFLICT`.
  - `PublicBundleFile.to_dict()`: removed dead `base64` fallback and unused `import base64`; non-UTF-8 bytes now raise `BrainError(ErrorCode.INVALID_INPUT, "non-utf8 public bundle file")` matching `sp6-public-bundle-revocation.md` and `PublicBundleArchive` UTF-8-only guarantees.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | `apply_proposal` mutates checkout/head only after full approval, metadata, channel, signer, nonce, and target identity verification pass. |
| 2 | Restore, rollback and migration rewind state | `holds` | Nonce consumption and `trust_generation` binding hold across `approve_proposal` and `apply_proposal`. |
| 3 | Old binaries, old data, version fences | `holds` | Strict matrix parity assertions catch field/version drift across docs, JSON fixtures, and code. |
| 4 | Every path to the same invariant | `fixed here` | Expiry `>=` now matches across Streams C and D and core maintenance/policy helpers; `apply_proposal` now checks channel and signer like `approve_proposal`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Exact cutoff `now == expires_at` fails closed on both approve and apply. |
| 6 | Authority, identity and scope | `fixed here` | `apply_proposal` refuses omitted expiry/nonce/channel metadata, forbids `TERMINAL` on `HIGH` actions, and requires `signer_id` on key channels; `ApprovalAuditRecord` forbids downgrading `ALWAYS_HIGH_ACTIONS` to `LOW`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Conflicting `build_rights_matrix` duplicate digests raise `INVALID_INPUT`; non-UTF-8 `PublicBundleFile.to_dict()` fails closed (`INVALID_INPUT`) with zero base64 fallback. |
| 8 | What actually left, and to whom | `holds` | Manifests and archive files reject non-UTF-8 encodings cleanly before emission. |
| 9 | The world outside the daemon | `holds` | Apply-phase physical ID & target digest re-verification runs before mutating any state. |
| 10 | Evidence and oracles | `fixed here` | Added full 10-field fixture/DTO matrix assertions in `test_sp6_proposal_oracle.py` and dedicated negative + positive boundary twins in `test_p2_3_boundary_and_fail_closed_invariants`. |
| 11 | The document agrees with itself | `fixed here` | Synchronized `eligibility_matrix.json`, `jev_cost_approvals_durability.json`, `sp6-metrics-report-oracle.md` (§3.3/§3.4, Sample C, `A-P3`), and [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
