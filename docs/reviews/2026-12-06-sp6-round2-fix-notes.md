# SP6 Round-2 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `4bb48702770f5b9599e4c0d152ce45e006c6d237` (Round-1 remediation commit)
- **Independent reviewers:** `codex exec` (Streams A+B, Streams C+D) + fresh `research` subagent (`088307ef-2da0-4deb-a82e-54026e973c0f`)
- **Regression suites:** [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py), [`tests/domain/test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py), [`tests/domain/test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py) *(Note: the prefixless path-splitting heuristic in `R2-1` was superseded by the owner-approved SP1 D6 boundary in [`2026-12-06-sp6-round5-fix-notes.md`](2026-12-06-sp6-round5-fix-notes.md), while `R2-1` `_leak_scan` and `R2-2..R2-5` remain intact.)*

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## R2-1 — Stream C Privacy Path Symmetry, `/`-Split Secrets & `_leak_scan` Hardening

### 1. Invariant
Public bundle path filtering and post-stage archive inspection must enforce the exact same privacy/entropy boundary without rejecting clean multi-segment public filenames, and static leak scanning must avoid super-linear backtracking, catch blocked secret filenames, and omit raw secret keys from finding labels.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Extracted shared `_is_credential_shaped_segment` and `_check_public_path_privacy` used identically by `make_privacy_public_filter` and `assert_archive_privacy_clean`.
  - Strips benign lowercase ASCII file extensions (`1..5` alpha chars with non-empty base) before checking credential shapes (`+=:@`, `>= 3` digits, mixed upper/lower + digit, or `>= 2` lowercase-to-uppercase transitions) so benign paths (`references/api/getting_started_with_superbrain.md`, `skills/clean-guide/SKILL.md`) pass both paths while `/`-split credentials (`wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`) are rejected by both.
  - Kept timestamp fields (`published_at`, `revoked_at`) under `path_policy` while passing `target_destination`, manifest `bundle_path`s, and archive `bundle_path`s through `_check_public_path_privacy`.
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Replaced URL userinfo alternation in `_SECRET_VALUE_RE` with linear `O(n)` `_has_url_userinfo` scanning around `"://"`.
  - Added `_BLOCKED_SECRET_FILENAME_RE` (`blocked_secret_filename`) covering `.env` / `.env.*`, `.npmrc`, `.pypirc`, `.netrc`, `.pgpass`, `.htpasswd`, `id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`, `credentials.json`, `secrets.{json,yml,yaml}`, and `service[-_]account.json`.
  - Changed `visit` mapping context from `{path}.{key}` to static indexed `{path}[key#{idx}]` so secret mapping keys are never echoed in finding strings.
- Checked [`src/superbrain/application/privacy.py`](../../src/superbrain/application/privacy.py) (`FilterPolicy` / `_userinfo`): left core SP1 privacy engine untouched and composed strictly in the SP6 privacy adapter.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Pure stateless privacy and leak checks execute before export intent commit and emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Path privacy and secret pattern scanning have no durable store revision or epoch state. |
| 3 | Old binaries, old data, version fences | `holds` | `assert_archive_privacy_clean` still checks `PUBLIC_MANIFEST_VERSION` and `PUBLIC_ARCHIVE_VERSION` first. |
| 4 | Every path to the same invariant | `fixed here` | Both `make_privacy_public_filter` and `assert_archive_privacy_clean` now route paths through `_check_public_path_privacy`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Replaced potential regex backtracking on malformed URLs with strictly linear `O(n)` `_has_url_userinfo`. |
| 6 | Authority, identity and scope | `holds` | Internal ID tokens and paths remain blocked from all public manifest fields and archive files. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Non-UTF-8 content, split secrets, and blocked secret filenames fail closed with `PRIVACY_FILTER_REJECTED` or `INTERNAL_REF_LEAK`. |
| 8 | What actually left, and to whom | `fixed here` | Mapping keys are scrubbed to `[key#{idx}]` in leak findings so sensitive keys cannot leak via diagnostics. |
| 9 | The world outside the daemon | `holds` | Zero filesystem writes or unapproved egress occur inside privacy filtering or archive verification. |
| 10 | Evidence and oracles | `fixed here` | [`test_round2_stream_c_privacy_and_leak_scan`](../../tests/domain/test_sp6_review_round2.py) tests benign vs `/`-split secrets, 8000-char URL scan, secret filenames, and scrubbed keys. |
| 11 | The document agrees with itself | `holds` | Aligns with Stream C redaction and fail-closed leak gates in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md). |

---

## R2-2 — Stream C Staged Archive Parity, Pre-Filter UTF-8, Write-Ahead Hook, Readiness Batch & `O(1)` Reconcile

### 1. Invariant
Pre-publish verification and staged bundle construction must bind filtered bytes, rights/attribution/license metadata, manifest digests, and emitted archive files end-to-end, persist durable write-ahead intents before external emission, enforce batch limits on readiness, and reconcile sequence history ambiguation-free without `O(max_seq)` allocation.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py):
  - `_verify_resource_rights`: verified `entry.resource_digest != resource.source_digest` fails with `RIGHTS_UNVERIFIED`.
  - `_stage_one_candidate` and `verify_pre_publish`: enforced `_require_utf8_bytes` both before AND after calling `filter_fn`.
  - `StagedPublicBundle.__post_init__`: verified internal parity across `archive.manifest`, `manifest_digest`, `archive_digest`, `manifest.skills`, `skill_records`, `filtered_bytes_by_path`, skill `license_spdx`, bundle digests, archive file bytes/order, `approval_resource_digests`, and `approval_subject_id`.
  - `verify_pre_publish`: verified live `bundle_license`, skill `summary`/`license_spdx`, resource `license_spdx`/`attribution`/`sha256`/`size_bytes`, and exact archive file tuple ordering against `rights_matrix` and `current_candidates`.
  - `publish_approved_bundle`: added `on_intent_committed` callback invoked immediately after `commit_export_intent` and before `emit_fn`.
- [`src/superbrain/domain/improvement/public_bundle/revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py):
  - `reconcile_policy_exports`: raised `ErrorCode.INTEGRITY_FAILURE` on conflicting `known_records` entries sharing a `public_id`, and replaced `set(range(1, max_seq + 1))` with `O(len(by_seq))` contiguous bounds/count check.
- [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py):
  - `inspect_public_bundle_readiness`: enforced `MAX_BUNDLE_SKILLS`, duplicate `public_name`, and duplicate `skill_ref` batch checks matching `stage_public_bundle`.
  - `publish_public_bundle_checked`: forwarded `on_intent_committed` to `publish_approved_bundle`.
  - `_match_known_records`: enforced UTF-8 decode checks on both `res.raw_bytes` and `f_bytes` (catching `UnicodeDecodeError`).
- [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py): updated `test_p1_2` positive twin to exercise `publish_public_bundle_checked` end-to-end.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `fixed here` | `on_intent_committed` surfaces durable `MAYBE_EXPORTED` policy and lock HWM before `emit_fn` runs or raises. |
| 2 | Restore, rollback and migration rewind state | `holds` | Reconciliation still enforces contiguous sequence HWM and unioned security epochs across repeated restores. |
| 3 | Old binaries, old data, version fences | `holds` | `expected_hwm` and manifest sequence/version checks reject stale or forged bundles. |
| 4 | Every path to the same invariant | `fixed here` | Pre-filter UTF-8, `rights_matrix` digest checks, batch uniqueness/size limits, and archive parity now match across `inspect_public_bundle_readiness`, `stage_public_bundle`, `verify_pre_publish`, and `_match_known_records`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `reconcile_policy_exports` checks contiguous sequence coverage in `O(len(by_seq))` time and `O(1)` extra space, eliminating `10^9` sequence OOM risk. |
| 6 | Authority, identity and scope | `fixed here` | Ambiguous `known_records` entries sharing a `public_id` fail closed rather than silently overwriting last-wins mappings. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Binary bytes fail pre-filter UTF-8, tampered `StagedPublicBundle` fails `__post_init__`, and `MAX_BUNDLE_SKILLS` + 1 fails readiness. |
| 8 | What actually left, and to whom | `fixed here` | `verify_pre_publish` ensures `staged.archive.files`, licenses, and attributions match approved bytes verbatim before `emit_fn` receives `staged.archive`. |
| 9 | The world outside the daemon | `holds` | Post-approval rights/attribution drift in `rights_matrix` blocks publish before any emission callback fires. |
| 10 | Evidence and oracles | `fixed here` | [`test_round2_stream_c_exporter_revocation_and_app`](../../tests/domain/test_sp6_review_round2.py) and updated `test_p1_2` test every failure mode and positive twin. |
| 11 | The document agrees with itself | `holds` | Lifecycle gates match [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) and [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## R2-3 — Stream D Managed-Markdown Preference Gate, Scoped `allow_agent_reported`, Static Apply Auth & Matrix Parity

### 1. Invariant
Preference-only evidence may qualify solely for static low-risk managed-markdown targets with an explicit `managed_slice_digest`, `allow_agent_reported=True` may unlock only `AGENT_REPORTED` items, static proposals must fail closed at apply without explicit apply approval or grant generation, and matrix fixtures/docs/tests must agree on scope, channels, Layer-2 conditions, and `risk_policy_version`.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/proposal_gen/_evidence.py`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py):
  - Restricted `preference_allowed` to non-empty targets where every target has `managed_format is ManagedFormat.MARKDOWN`, `managed_slice_digest is not None`, and no `outside_guidance_block`/`executable`/`command_reference` flags.
  - Restricted `allow_agent_reported` strictly to `EvidenceSource.AGENT_REPORTED` so `TOOL_OBSERVED` proof/command checks and `USER_CONFIRMED` preference/policy checks are never bypassed.
- [`src/superbrain/domain/improvement/proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py):
  - Required explicit `apply_approval` or `grant_trust_generation` in `apply_proposal` when `record.change_proposal is not None` (`apply_approval_or_grant_required`).
  - Updated `evaluate_end_to_end_oracle` to build a fresh `build_apply_challenge` and pass full `apply_approval`, `apply_channel`, `apply_signer_id`, `now`, and `consumed_nonces` for static applies unless testing grant revocation/override (`grant_active is False` or `grant_trust_generation is not None`).
  - Updated `c3-dynamic-lesson` evidence description to align with `_evidence.py` (`tool_observed` proofs; `user_confirmed` disallowed; `lesson_confirm` separate).
- [`tests/fixtures/sp6/proposal_gen/eligibility_matrix.json`](../../tests/fixtures/sp6/proposal_gen/eligibility_matrix.json) and [`docs/design/sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md):
  - Aligned `c3-dynamic-lesson` and `c4-dynamic-tool-guidance` scope to `project|owner`, aligned `c6-dynamic-project-text-bypass` scope to `project`, and updated `c3-dynamic-lesson` evidence note.
- [`tests/domain/test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py) and [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py):
  - Added fixture/matrix parity assertions for `scope`, `expected_channels`, `terminal_requires_layer2_verified`, and per-case `risk_policy_version`; updated `test_p1_3` (`C2 + PREFERENCE` with valid proof) and `test_p2_3` (isolated missing `apply_proposal` metadata kwargs).

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | `generate` and `approve` remain non-mutating until phase-3 `apply_proposal` succeeds cleanly. |
| 2 | Restore, rollback and migration rewind state | `holds` | Explicit `grant_trust_generation` remains checked against live `trust_generation` during recovery apply. |
| 3 | Old binaries, old data, version fences | `fixed here` | `_run_fixture_case` asserts live `risk_policy_version` on every evaluated stage across fixture cases. |
| 4 | Every path to the same invariant | `fixed here` | Preference targets in `_evidence.py` match `classify_proposal_risk` (`ManagedFormat.MARKDOWN` + `managed_slice_digest is not None`), and `evaluate_end_to_end_oracle` exercises `build_apply_challenge`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Phase-3 apply challenge expiry (`now >= expires_at`) and nonce consumption are enforced cleanly by `evaluate_end_to_end_oracle`. |
| 6 | Authority, identity and scope | `fixed here` | Static `apply_proposal` refuses execution when both `apply_approval` and `grant_trust_generation` are `None`; `c6-dynamic-project-text-bypass` matrix scope pinned strictly to `project`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | `allow_agent_reported=True` on `c6` no longer accepts unproved `TOOL_OBSERVED` or technical `USER_CONFIRMED` items; `RAW` targets reject `PREFERENCE` claims. |
| 8 | What actually left, and to whom | `holds` | Rejected apply outcomes mutate zero checkout targets and return typed reason codes only. |
| 9 | The world outside the daemon | `holds` | `test_end_to_end_oracle` and checkout tests verify zero mutations when phase-3 apply fails on degraded `Layer2State`. |
| 10 | Evidence and oracles | `fixed here` | [`test_round2_stream_d_evidence_apply_and_e2e`](../../tests/domain/test_sp6_review_round2.py) and updated matrix/remediation tests verify positive and negative twins for every rule. |
| 11 | The document agrees with itself | `fixed here` | `c3`/`c4` dynamic scopes, `c3` evidence text, `c6` text bypass scope, channels, Layer-2 gates, and `risk_policy_version` match across code, design doc, and JSON fixtures. |

---

## R2-4 — Stream B `INACTIVE` Precedence, `O(1)` Chronological Carryover, Out-of-Window Diagnostics & Batch Validation

### 1. Invariant
Inactive lessons must short-circuit to `INELIGIBLE_INACTIVE` ahead of exclusion/skill delivery, carryover detection must test delivery chronology before task start in `O(1)` time/space, late outcomes must clear secondary diagnostic flags alongside unknown primary outcomes, and batch evaluation must catch Option (ii) excluded `SHOW` rows, cross-bucket task conflicts, mixed modes, invalid selection propensities, and expected-vs-declared propensity drift.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py):
  - Moved `lifecycle_state is not LessonLifecycleState.ACTIVE` check first in `_non_eligible_assignment` (before `is_never_held_out` and `CandidateKind.SKILL`).
  - Replaced `_lesson_shown_seqs` (`set[int]`) with `_checkout_delivery_counter`, `_task_first_delivery`, and `_lesson_recent_shows` (superseded in [`2026-12-06-sp6-round3-fix-notes.md`](2026-12-06-sp6-round3-fix-notes.md) `P1-2` by `_lesson_task_first_show` retaining earliest show delivery per task without `[-2:]` eviction), checking `s_tid != task_id and s_deliv < first_deliv and 0 < (task_seq - s_tseq) <= cooldown`.
- [`src/superbrain/domain/measurement/holdout/_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py):
  - Moved `HoldoutArm.INELIGIBLE_INACTIVE` check immediately after `DISCOVER` in `classify_observation`.
  - Flagged `OPTION_II_INDEPENDENT_PER_LESSON` non-denominator `SHOW` rows with `"option_ii_eligible_excluded_from_denominator"`.
  - Cleared `repeat_error=None` and `user_correction=None` when `not within_outcome_window`; renamed secondary flag conflicts from `"conflicting_task_outcomes"` to `"conflicting_secondary_diagnostics"`.
- [`src/superbrain/domain/measurement/holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py):
  - Added `mixed_policy_modes`, `invalid_selection_probability` (`<= 0.0` or `> 1.0`), and `expected_vs_declared_propensity_mismatch` checks in `_evaluate_lesson_preliminary`.
  - Added cross-bucket `(lesson_ref, task_id)` conflict detection between `"randomized"` and non-inactive rows (`"inconsistent_task_assignment"`, plus `"holdout_item_delivered"` if conflicting row delivered while randomized row held out) in `evaluate_holdout_batch`.
- [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`docs/reviews/2026-12-06-sp6-round1-fix-notes.md`](2026-12-06-sp6-round1-fix-notes.md), and [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py): updated design contracts, Round-1 `_lesson_shown_seqs` note, and `test_p2_2`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Delivery replay idempotency (`_idempotency`) preserves original carryover and assignment decisions cleanly. |
| 2 | Restore, rollback and migration rewind state | `holds` | `_lesson_recent_shows` and batch grouping key strictly on full 4-tuple `LessonRef` including `revision_epoch`. |
| 3 | Old binaries, old data, version fences | `fixed here` | `_evaluate_lesson_preliminary` now rejects mixed `HoldoutPolicyMode` values alongside mixed `policy_version` strings. |
| 4 | Every path to the same invariant | `fixed here` | `INELIGIBLE_INACTIVE` precedence now agrees between `_non_eligible_assignment` and `classify_observation`; cross-bucket `(lesson_ref, task_id)` conflicts route cleanly to `inconsistent_task_assignment`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `O(1)` chronological delivery tracking prevents late Delivery-2 shows from back-contaminating already-started overlapping tasks; `within_outcome_window=False` clears `repeat_error` and `user_correction`. |
| 6 | Authority, identity and scope | `holds` | Delivery counters, first-delivery indices, and recent-show history remain partitioned by `(principal_id, repo_id, checkout_id)`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Option (ii) excluded `SHOW`, `selection_probability=0.0`, propensity mismatch, and conflicting secondary diagnostics fail pipeline integrity fail-closed. |
| 8 | What actually left, and to whom | `fixed here` | Inactive lessons marked excluded or skill-typed return `delivered=False` cleanly; cross-bucket holdout delivery triggers `holdout_item_delivered`. |
| 9 | The world outside the daemon | `not applicable` | Pure simulation and evaluation domain module without external filesystem or network calls. |
| 10 | Evidence and oracles | `fixed here` | [`test_round2_stream_b_holdout_chronology_and_validation`](../../tests/domain/test_sp6_review_round2.py) tests positive/negative overlapping carryover, precedence, window cutoffs, Option (ii), and batch violations. |
| 11 | The document agrees with itself | `fixed here` | [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md) documents `SecondaryDiagnosticsDto`, `ExposureTierDto`, carryover chronology, out-of-window clearing, and all new violation codes. |

---

## R2-5 — Stream A Model Bounds, Attribution Ordering, Passive Scope Join & Documentation Parity

### 1. Invariant
Audit and lesson inputs must reject non-signer `HIGH` approvals and out-of-range rates/CIs at construction, skill claims and observations must honor nominated delivery bindings and `VERIFIED_HOST` + non-empty digest gates without creating ghost slices, passive joins must stay scoped to matching repo/harness/OS with `None` session means on zero-observed slices, and docs/ledgers must match exact code contracts and counts.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py):
  - `ApprovalAuditRecord.__post_init__`: required `self.channel in _ka.SIGNER_CHANNELS` whenever `self.risk_level is _ka.RiskLevel.HIGH` (rejecting `TERMINAL`).
  - `LessonBenefitInput.__post_init__`: enforced `0.0 <= rate <= 1.0` for non-None rates, `ci_low <= ci_high`, and `ci_low <= effect_estimate <= ci_high`.
- [`src/superbrain/domain/measurement/metrics/calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py):
  - `compute_funnel` (`agent_claims`): added `(c.delivery_id, c.skill_ref.key()) in nom_pairs` to `ok_deliv`.
  - `compute_funnel` (`observed_skill_uses`): checked `obs.source_verification is not m.CaptureTier.VERIFIED_HOST` first (routing to `unv_o`), and gated `local_match`/`loc_tot` increments on non-empty `obs.resource_digests` (preventing ghost slices).
  - `compute_passive`: scoped session-to-task joins by `(repo_id, harness_id, os_name)` and set `sl_obs = []` whenever `not auto_on or not obs_tl`.
- [`docs/design/sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), and [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py):
  - Updated Lens #3 error text to `"spec pin mismatch"` across all 3 pins, updated `test_p2_1` to test all 3 pins, fixed ledger request breakdown (`11` total = `10` work [`9` unique + `1` retry] + `1` `discover`), `A-P3`/orphan honesty, and verified counts.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Claim and observation deduplication keys remain stable and idempotent. |
| 2 | Restore, rollback and migration rewind state | `holds` | `nom_pairs` and slice keys continue using full 4-tuple `SkillRef.key()` across epochs. |
| 3 | Old binaries, old data, version fences | `fixed here` | All 3 pins (`spec_path`, `spec_sha256`, `base_commit`) are tested on both `MetricsOracleInput` and `parse_metrics_input`. |
| 4 | Every path to the same invariant | `fixed here` | Unverified `observed_skill_uses` never fall into `local_match`, empty digests match `SkillReadAckRecord` strictness, and `agent_claims` mirror send receipts on `nom_pairs`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Pure synchronous deterministic computation without locks or shared mutable state. |
| 6 | Authority, identity and scope | `fixed here` | `ApprovalAuditRecord` blocks `HIGH` + `TERMINAL`, and `compute_passive` prevents cross-repo/harness/OS `task_id` collisions from leaking `task_kind` or `capture_tier`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Out-of-bounds lesson rates/CIs fail at `__post_init__`, and orphan-only passive slices (`obs_t == 0`) yield `turns_mean=None`, `tokens_mean=None`, `duration_mean_ms=None`. |
| 8 | What actually left, and to whom | `holds` | Unnominated skill claims on a real `delivery_id` and unverified local observations never inflate delivered/observed slice telemetry. |
| 9 | The world outside the daemon | `fixed here` | Unverified local digest matches stay in `unverified_observed_count` while only `VERIFIED_HOST` local matches with digests reach `local_match`. |
| 10 | Evidence and oracles | `fixed here` | [`test_round2_stream_a_metrics_validation_and_attribution`](../../tests/domain/test_sp6_review_round2.py) and `test_p2_1` cover negative witnesses and positive twins for every change. |
| 11 | The document agrees with itself | `fixed here` | Fixed `"spec pin mismatch"` in `sp6-metrics-report-oracle.md`, request counts/3-pin wording in `sp6-handover-ledger.md`, and `_lesson_shown_seqs` type in `round1-fix-notes.md`. |
