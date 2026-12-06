# SP5 Parallel Work — Round 3 Fix Note (`Codex #1–#8` & Subagent `SP5-R3-N1`, `SP5-R3-N2`)

**Baseline commit:** `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`bd4ef4b`)  
**Previous R3 review target commit:** `5b9f9ace66e7ae7fe693c2cccaa09de0e5a9f0c8` (`5b9f9ac`)  
**Review Round 3 sources:** Codex CLI snapshot review (`Changes Requested`, 8 blocking P1/P2 findings) & Read-only `research` subagent `80b0886e` (`Approve`, 2 non-blocking P3 observations)

---

## Finding 1 — Codex #1 (P1) & Subagent `SP5-R3-N2` (P3): Scanner Evidence Coverage (`SKILL.md`, Mixed `NOTICE*`, Copyleft Hint Normalization, Unrecognized Notices, Deep Assets, Enclosing & Agency Evidence)

### 1. Invariant
Every license-bearing declaration on a skill or any bundled resource (across `SKILL.md`, manifests, local/enclosing `LICENSE*`, `NOTICE*`, and arbitrary asset offsets, excluding non-authoritative fenced markdown code samples) must be extracted without suppression or silent fallback and evaluated fail-closed when restricted, conflicting, or unrecognized.

### 2. Sibling Sweep
Checked every license discovery and normalization surface in `scripts/inventory_sp5_catalog.py` and shared domain parser `src/superbrain/domain/catalog/_license_evidence.py`:
- **`SKILL.md` inspection (`_detect_skill_license`, `_build_entry`):** `_build_entry` now passes full `skill_md_text` to `_detect_skill_license`, extracting both non-fenced `SPDX-License-Identifier:` headers (`extract_spdx_headers(..., is_markdown=True)`) and non-fenced restricted body clauses (`detect_body_restricted_labels`) so contradictory `SKILL.md` declarations (e.g., `<!-- SPDX-License-Identifier: GPL-3.0-only -->` under MIT frontmatter/`LICENSE`) yield `LicenseStatus.CONFLICTING` and block SP6 export, while code examples inside fenced blocks remain ignored.
- **`_normalize_license_label` (`normalize_license_label` in `_license_evidence.py`):** Checked alongside `_SEE_LICENSE_FILE_HINTS`; before returning `None` for `"see license"` / `"complete terms in license.txt"`, now preserves all restricted/copyleft/NC labels via `is_restricted_license_label` (closing `SP5-R3-N2` for `GPL-3.0-only (see LICENSE)` / `CC-BY-NC-4.0 (see LICENSE)` in frontmatter, manifests, and SPDX headers).
- **`NOTICE*` & `LICENSE*` all-rights-reserved suppression (`extract_license_file_labels`):** When `is_notice=True`, any `"all rights reserved"` / `"all-rights-reserved"` emits `"Proprietary"` regardless of MIT/Apache grant phrases elsewhere in the file. When `is_notice=False`, `"all rights reserved"` is ignored only on explicit `"copyright ..."` lines alongside a permissive grant; any non-copyright `"all rights reserved"` emits `"Proprietary"`. Also recognized standalone `"MIT License"` header lines (`_STANDALONE_MIT_RE`) matching real minimal MIT files (`case_09`).
- **Lone unrecognized notices & deep asset SPDX headers (`_classify_bundled_resource_license`):** Lone unrecognized notice labels preserve `spdx_or_label=labels[0]` with `LicenseStatus.UNKNOWN` (never collapsing to `"unknown"`). General bundled assets scan full decoded text (`strip_markdown_fenced_blocks` for markdown, no 4096-char cutoff) so deep headers past char 4096 are preserved.
- **Multiple enclosing `LICENSE*` files, agency entries, & all-restricted agreement (`_detect_skill_license`):** Removed inner `break` over enclosing directory children so multiple `LICENSE*` files in one enclosing directory are all checked. Evaluated local `observations` before the `AGENCY_AGENTS` cross-reference fallback so explicit local declarations on agency items are never suppressed. Prioritized `all(is_restricted_license_label(lbl))` -> `LicenseStatus.RESTRICTED` over conflict when multiple observations agree on restricted class (`tai-chinh-investopedia` preserved cleanly at `11` restricted / `163` `unknown_fail_closed`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Scanner read pass is pure; report publication addressed under Codex #8 below. |
| 2 | Restore, rollback and migration rewind state | not applicable | Stateless read-only scanner extracting current disk bytes. |
| 3 | Old binaries, old data, version fences | holds | Fixture schema `v1` unchanged; regenerated O6 counts stay deterministic (`448`, `190`, `637`, `20`, `1`). |
| 4 | Every path to the same invariant | fixed here | Shared `_license_evidence.py` governs `SKILL.md`, manifests, local/enclosing `LICENSE*`, `NOTICE*`, assets, and `import_validator.py`. |
| 5 | Concurrency, shutdown and cutoffs | holds | Full-file text scan without the 4096-byte cutoff, bounded by cycle-tracked junction walk. |
| 6 | Authority, identity and scope | holds | Explicit skill/resource evidence takes precedence over enclosing pack or cross-reference defaults; owner decisions stay `PROPOSED`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Non-fenced `SKILL.md` SPDX/copyleft, mixed `NOTICE*`, copyleft `see LICENSE` hints, and unrecognized notice expressions fail closed. |
| 8 | What actually left, and to whom | holds | Host paths and raw sync UUIDs remain scrubbed from generated fixtures (`test_committed_o6_inventory_fixtures_consistency`). |
| 9 | The world outside the daemon | holds | Strictly read-only inert byte inspection; markdown code fences excluded cleanly (`cua-driver/EMBEDDING.md`, fenced sample twin). |
| 10 | Evidence and oracles | fixed here | Added positive (`skillmd-fenced-ok`, `positive-mit`) and negative twins for every path in `test_sp5_catalog_import.py`. |
| 11 | The document agrees with itself | holds | O6 counts (`448`, `190`, `637`, `20`, `1`) and `dec:local:restricted:66f037cc` remain 1:1 with `docs/design/sp5-b-license-import-inventory.md`. |

---

## Finding 2 — Codex #2 (P1): Direct Import Metadata-vs-Bytes Reconciliation (`validate_import_candidate`)

### 1. Invariant
Catalog import and public-export admission decisions must reconcile caller-supplied license classifications and public notice artifacts against the exact content bytes hashed into the approved resource closure rather than trusting unverified metadata labels or bare filename emptiness checks.

### 2. Sibling Sweep
Checked `src/superbrain/domain/catalog/import_validator.py`, `src/superbrain/domain/catalog/__init__.py`, and `src/superbrain/domain/catalog/_license_evidence.py`:
- **All scopes (`validate_import_candidate`, `_check_closure_and_bytes`):** Added `reconcile_bundle_license_bytes(candidate.skill_license, candidate.resources)` directly inside `validate_import_candidate`, running across `ScopeKind.PROJECT`, `ScopeKind.OWNER`, and `ScopeKind.PUBLIC` both with and without an `ImportApproval`.
- **Byte-vs-metadata checks (`reconcile_bundle_license_bytes`):** Inspects `SKILL.md` (frontmatter + non-fenced SPDX + copyleft clauses), manifests (`skill.json`, `package.json`, `.claude-plugin/plugin.json`), `LICENSE*`, `NOTICE*`/`*third_party*` (`is_notice=True`), and general bundled assets (non-fenced SPDX/copyleft). Contradictions (`"license_metadata_contradicts_bytes"`), unbacked `VERIFIED` `skill_license` claims, and verified resource metadata diverging from skill license on un-annotated assets fail closed and narrow `internal_import_right` / `redistribution_right` to `RESTRICTED` or `UNKNOWN_FAIL_CLOSED`.
- **Public notice check (`ScopeKind.PUBLIC`):** Replaced the filename-and-non-whitespace check with `verified_notice_present` (true only when a non-empty `LICENSE*`/`NOTICE*` file verifies to the skill's declared license with zero restricted/conflicting/unrecognized labels), ensuring `missing_notice_or_license_file_for_public_export` and `license_metadata_contradicts_bytes` reject forged notices even with valid matching approvals.
- **Public export parity (`__all__` in `domain/catalog/__init__.py` & `import_validator.py`):** Shared `is_restricted_license_label` and `_license_evidence.py` helpers cleanly within existing import boundaries.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | not applicable | Pure stateless domain validator returning `ImportValidationResult`. |
| 2 | Restore, rollback and migration rewind state | holds | `_verify_approval` continues checking `trust_generation`, `revision_epoch`, and expiry alongside live byte reconciliation. |
| 3 | Old binaries, old data, version fences | holds | `CATALOG_SCHEMA_VERSION = 1` and all 19 `import_cases_v1.json` oracle cases remain schema-compatible and verified. |
| 4 | Every path to the same invariant | fixed here | Direct validator (`validate_import_candidate`) now enforces the same inert byte-parsing grammar (`_license_evidence.py`) as the CLI scanner. |
| 5 | Concurrency, shutdown and cutoffs | holds | Bounded per resource/total byte limits checked cleanly without skipping byte inspection. |
| 6 | Authority, identity and scope | fixed here | Approval digest closure cannot launder contradicted or mutated license metadata over identical bytes across `project`, `owner`, or `public`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Contradictory/unrecognized `SKILL.md`, `LICENSE*`, `NOTICE*`, manifest, or asset bytes narrow rights and force `REJECTED`. |
| 8 | What actually left, and to whom | holds | Public-scope export requires genuinely verified `LICENSE*`/`NOTICE*` bytes matching the conditional SPDX license before `ACCEPTED`. |
| 9 | The world outside the daemon | holds | Zero execution/subprocess/filesystem mutation; raw bytes verified directly against hashed closure. |
| 10 | Evidence and oracles | fixed here | Verified all 19 `import_cases_v1.json` cases plus contradictory notice (`project`/`owner`/`public`), replay mutation, and public positive twin. |
| 11 | The document agrees with itself | holds | Matches `docs/design/sp5-b-license-import-inventory.md` §3.1 and §4 SP6 pre-publish gates. |

---

## Finding 3 — Codex #3 (P2) & Subagent `SP5-R3-N1` (P3): Consistent Ancestor `USER_CONFIRMED` Verification Across Lifecycle Oracle and Merge

### 1. Invariant
Proof verification and end-to-end lifecycle reassessment must honor valid owner-approved `USER_CONFIRMED` ancestor proofs under `provenance.merged_from` using the same authority context (`owner_id`, `store_id`, `trust_generation`) and merge-approval binding as `merge_lessons`, rather than accepting them during merge only to reject them on reassessment.

### 2. Sibling Sweep
Checked `src/superbrain/domain/lessons/lifecycle.py` and `src/superbrain/domain/lessons/conflict_and_merge.py`:
- **`lifecycle.py` (`_merged_digest_map`, `_verify_user_confirmed_proof`, `verify_lesson_proof`):** Added `merge_approval: LessonApprovalEvidence | None = None` to `verify_lesson_proof`, `verify_and_queue_conflict_check`, and `reactivate_from_dormant`. For `USER_CONFIRMED` proofs matching `(pid, prev)` in `merged_from`, verifies `merge_rule_status == "owner_approved"` and `merge_approval_id is not None` (plus full `merge_approval` tuple when supplied, or required for unactivated `CANDIDATE` / `DORMANT` states), validates the ancestor confirmation against `(pid, prev, merged_targets[(pid, prev)])` via `validate_approval_subject`, and rejects if any non-superseded ancestor `USER_CONFIRMED` proof fails (`uc_failures` check).
- **`conflict_and_merge.py` (`evaluate_lesson_lifecycle_oracle`, `merge_lessons`):** `evaluate_lesson_lifecycle_oracle` accepts optional `merge_approval` and forwards resolved `(store_id, trust_gen, merge_approval)` consistently across `CANDIDATE` queueing and `PENDING_CONFLICT_CHECK`/`ACTIVE` reassessment. Re-checked `reactivate_from_dormant` and `resolve_conflicted_lesson`: dormant requires genuinely new independent evidence (`proof_digest`/`independence_key` deduplication unchanged) while merged records honor owner-approved ancestor lineage.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Pure lifecycle transitions emit atomic `(LessonRecord, LessonLedgerEntry)` results. |
| 2 | Restore, rollback and migration rewind state | fixed here | Reassessment validates every ancestor confirmation against current live `store_id` and `trust_generation`, invalidating stale merged lessons after rewind. |
| 3 | Old binaries, old data, version fences | holds | `LessonProvenance.merged_from` and `LessonRecord` schema preserved; moved `normalize_evidence_submission` to `_lifecycle_types.py` keeping `lifecycle.py` <= 548 lines. |
| 4 | Every path to the same invariant | fixed here | `merge_lessons`, `verify_lesson_proof`, `verify_and_queue_conflict_check`, and `evaluate_lesson_lifecycle_oracle` now agree cleanly on merged `USER_CONFIRMED` proofs. |
| 5 | Concurrency, shutdown and cutoffs | not applicable | Pure synchronous domain evaluation. |
| 6 | Authority, identity and scope | fixed here | Requires explicit `owner_approved` merge provenance (and `merge_approval` binding merged `content_digest` on `CANDIDATE`/`DORMANT` or when supplied) before honoring ancestor confirmations. |
| 7 | Fail closed at limits and on the unknown | fixed here | Forged `CANDIDATE` without `merge_approval`, stale generation on an ancestor contributor, and conflicting `merged_from` digests all fail closed. |
| 8 | What actually left, and to whom | holds | Outbound sanitization and allowlists unchanged (`evaluate_lesson_egress` checked alongside assessment). |
| 9 | The world outside the daemon | not applicable | Pure domain functions; zero I/O or subprocess calls. |
| 10 | Evidence and oracles | fixed here | Reassessment tests pass on pending, active, dormant, and explicit `CANDIDATE + merge_approval` paths alongside forged-candidate rejection. |
| 11 | The document agrees with itself | fixed here | `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 documents reassessment parity under the same authority context. |

---

## Finding 4 — Codex #4 (P2): Mandatory `(store_id, trust_generation)` Authority Binding, Per-Branch Confirmation Verification, Empirical-Bypass Removal, and Diamond Merge Parity

### 1. Invariant
Every approval-bearing merge or lifecycle check must enforce live `(store_id, trust_generation)` authority context fail-closed, verify each confirmed parent branch independently so no valid branch masks a stale branch, forbid empirical-proof bypass of owner merge approval when confirmed parents participate, and enforce identical contributor digests across shared-ancestor diamonds.

### 2. Sibling Sweep
Checked all approval-accepting and merge functions across `src/superbrain/ports/lessons.py`, `_egress_utils.py`, `lifecycle.py`, and `conflict_and_merge.py`:
- **`LessonEgressPolicy` (`ports/lessons.py`) & `resolve_trust_generation` (`_egress_utils.py`):** Added `trust_generation: int = 1` to `LessonEgressPolicy` (`require_positive_int`); `resolve_trust_generation` enforces exact match when both `current_trust_generation` and `policy` are supplied and defaults from `policy.trust_generation`. Updated `test_sp5_lesson_lifecycle.py:639` (`revoke_lesson` positive test) to supply explicit `current_trust_generation=1`.
- **`validate_approval_subject` (`lifecycle.py`):** Now fails closed with `"rejected_missing_store_id"` / `"rejected_missing_trust_generation"` whenever `expected_store_id is None` or `current_trust_generation is None`. Wired resolved `store_id` & `trust_gen` into `resolve_conflicted_lesson`, `reactivate_from_suspended`, `reactivate_from_dormant`, `revoke_lesson`, `evaluate_lesson_lifecycle_oracle`, and `merge_lessons`.
- **Per-branch & no-bypass `merge_lessons` (`conflict_and_merge.py`):** `_collect_subject_targets` enforces digest consistency across `(lesson_a, lesson_b)` and all `merged_from` entries even for non-confirmed `TOOL_OBSERVED` diamond merges. `_parent_confirmed_keys` runs independently per branch (`keys_a, errs_a` and `keys_b, errs_b`); any `USER_CONFIRMED` non-`CANDIDATE` parent with empty keys or confirmation errors fails immediately (`_invalid`), preventing a valid branch from masking a stale branch. Removed the `not (proof_res.verified and proof_res.measured_effective)` guard so merging a `USER_CONFIRMED` parent ALWAYS requires owner merge `approval` (Stream C §4 parity).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | All checks run prior to emitting superseded parents or merged record. |
| 2 | Restore, rollback and migration rewind state | fixed here | Omitted `store_id`/`trust_generation` and mixed-generation merges (`pm1@gen1 + pc@gen2`) fail closed rather than silently bypassing trust generation checks. |
| 3 | Old binaries, old data, version fences | holds | `LessonEgressPolicy.trust_generation` defaults cleanly to `1` (`> 0`) at the end of dataclass fields, keeping positional construction compatible. |
| 4 | Every path to the same invariant | fixed here | `merge_lessons`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, `reactivate_from_dormant`, `revoke_lesson`, and `evaluate_lesson_lifecycle_oracle` all bind `(store_id, trust_generation)`. |
| 5 | Concurrency, shutdown and cutoffs | not applicable | Pure synchronous checks. |
| 6 | Authority, identity and scope | fixed here | Owner merge approval cannot be bypassed by co-merging empirical proofs; per-branch verification enforces each confirmed parent branch. |
| 7 | Fail closed at limits and on the unknown | fixed here | Missing authority context, conflicting diamond `(pid, prev)` digests, stale parent branches, and missing merge approvals fail closed. |
| 8 | What actually left, and to whom | holds | Outbound checks unchanged; `USER_CONFIRMED` merges remain quarantined/gated through Conflict Review before egress. |
| 9 | The world outside the daemon | not applicable | Pure domain checks without I/O. |
| 10 | Evidence and oracles | fixed here | Tested missing authority context, stale+valid branch masking, empirical-without-approval merge, and true shared-ancestor diamond `merge(merge(A,B), merge(A,C))` + digest-tamper negative twin. |
| 11 | The document agrees with itself | fixed here | Updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 for per-branch verification, mandatory authority context, and zero empirical bypass. |

---

## Finding 5 — Codex #5 (P1): Pre-Send Boundary Recheck & Unsent Reservation Cancellation (`jev_policy.py`)

### 1. Invariant
Every outbound transport attempt must re-verify live policy authorization, egress lineage, pinned model/price, concurrency headroom, and shared deadline *after* accounting reservation completes, cancelling any reservation without invoking transport if any precondition became stale.

### 2. Sibling Sweep
Checked all outbound dispatch paths in `src/superbrain/domain/selection/jev_policy.py` and `src/superbrain/adapters/jev/stub_transport.py`:
- **`_send_with_retry` (used by Request 1 `select`, Request 2 `rerank`, `dispatch_queued_select`, and `send_allowlisted_request`):** All 4 outbound paths funnel through `_send_with_retry`. Added post-`reserve_invocation` check right before `_dispatch_once` inspecting live `self._safe_snapshot()`, `_policy_stop(...)`, `pinned_model` / `pinned_price_per_million_usd` consistency, `len(self._in_flight) >= post_snap.max_concurrent`, and `self._clock.monotonic_ns() >= deadline_ns`. On any violation, calls `self._accounting.cancel_unsent_reservation(inv_id)`, omits transport dispatch (`0` calls), retains the cancelled record in `invocation_ids` (`outcome="cancelled_unsent"`, `$0` cost), and returns `(None, post_stop)`.
- **Verified `Step 6` (`_step6_verify` / `send_allowlisted_request`):** Continues verifying policy/epoch/lineage/deadline after transport response returns before admitting into cache or final delivery.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Pre-send reservation recorded before dispatch; `finally` marks `OUTCOME_UNKNOWN` only for invocations that actually cross to `_dispatch_once`. |
| 2 | Restore, rollback and migration rewind state | holds | Policy epoch or pinned model/price mutation during reservation cancels unsent attempt immediately. |
| 3 | Old binaries, old data, version fences | not applicable | Same `sp5-jev-policy-v1` contracts and `JevAccountingPort.cancel_unsent_reservation` port. |
| 4 | Every path to the same invariant | fixed here | Request 1, Request 2 rerank, queued selection, and allowlisted requests share `_send_with_retry`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Rechecks `deadline_ns` and `max_concurrent` after `reserve_invocation` before touching transport. |
| 6 | Authority, identity and scope | fixed here | Rechecks live `jev_enabled`, `policy_epoch`, egress flags, restriction status, and pinned price/model before transport. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed to local `RULES` fallback (or `(None, stop_reason)`) with `cancelled_unsent` accounting on any reservation-time change. |
| 8 | What actually left, and to whom | fixed here | Zero payloads leave to `transport.send` when post-reservation recheck fails. |
| 9 | The world outside the daemon | holds | Stub transport only; no network I/O in domain. |
| 10 | Evidence and oracles | fixed here | Added `_HookedAccountingStore` tests across Request 1 disable/deadline, Request 2 epoch bump, queued restriction, and allowlisted disable. |
| 11 | The document agrees with itself | holds | Aligns with `docs/design/sp5-a-offline-eval-spec.md` §4.4 ("never sleeps or sends past `deadline_ns`"). |

---

## Finding 6 — Codex #6 (P2): Accurate `SelectionTrace.jev_sent_candidate_ids` Reporting

### 1. Invariant
`SelectionTrace.jev_sent_candidate_ids` must record exclusively candidate IDs included in payloads actually dispatched to `JevTransportPort.send` during that selection delivery, remaining empty whenever zero transport invocations occur.

### 2. Sibling Sweep
Checked `src/superbrain/domain/selection/jev_policy.py` (`select`, `_run_remote_select`, `_send_with_retry`, `_rules_fallback`, `_finalize`):
- Moved candidate tracking into `_send_with_retry(..., sent_candidate_ids=sent_ids)` immediately *after* the post-reservation boundary check passes and *right before* `_dispatch_once` executes.
- Appends `payload.candidates` IDs and `payload.rerank_skills` `skill_id`s in deterministic unique order.
- Cache hits, pre-dispatch deadline expirations, queued `policy_epoch` aborts, budget exhaustion cutoffs, concurrency blocks, and post-reservation cancellations all skip `_dispatch_once` for Request 1 and therefore record `jev_sent_candidate_ids == ()` (`local_only_candidate_ids` unaffected). Checked `test_sp5_jev_policy.py` (`cand-public` send & Request 1+2 send continue passing).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Dispatched IDs recorded strictly upon passing pre-dispatch reservation boundary. |
| 2 | Restore, rollback and migration rewind state | holds | Queued epoch aborts record `jev_sent_candidate_ids == ()` matching 0 transport calls. |
| 3 | Old binaries, old data, version fences | holds | `SelectionTrace` schema unchanged. |
| 4 | Every path to the same invariant | fixed here | Both JEV-selected deliveries (`_finalize`) and fallback deliveries (`_rules_fallback`) receive the exact `tuple(sent_ids)`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Deadline/budget/concurrency cutoffs before transport report `jev_sent_candidate_ids == ()`. |
| 6 | Authority, identity and scope | holds | Restricted/local-only candidates never enter `payload` or `sent_ids`. |
| 7 | Fail closed at limits and on the unknown | holds | Pre-dispatch rejections accurately show zero disclosed candidates. |
| 8 | What actually left, and to whom | fixed here | `jev_sent_candidate_ids` matches 1-to-1 with payloads actually handed to `JevTransportPort.send`. |
| 9 | The world outside the daemon | holds | Verified directly against `StubJevTransport.calls`. |
| 10 | Evidence and oracles | fixed here | Tested across genuine send+retry, cache hit, exact-deadline abort, budget abort, queued abort, and Request 2 cancellation. |
| 11 | The document agrees with itself | holds | Selection trace semantics match spec §4.3 & §9. |

---

## Finding 7 — Codex #7 (P2): Offline Replay `confidence_threshold` Filtering and Mandatory `standard_served` Stratum

### 1. Invariant
Offline corpus validation and selector replay must enforce all four documented evaluation strata (including `standard_served` positivity against `legacy_served_ids`) and must exclude selector candidates below `budget.confidence_threshold` before cap and token-budget packing.

### 2. Sibling Sweep
Checked `src/superbrain/domain/selection/offline_eval.py`, extracted `src/superbrain/domain/selection/_eval_helpers.py`, `src/superbrain/ports/selection_eval.py`, and fixtures `eval_corpus_v1.json` & `eval_synthetic_rankings_v1.json`:
- **`validate_stratum_constraints` & `require_all_strata` (`_eval_helpers.py`):** Added explicit `EvalTaskStratum.STANDARD_SERVED` invariant check (`not lbl.no_suitable_skill` and `bool(pos & set(legacy_served_ids))`) and added `EvalTaskStratum.STANDARD_SERVED` to `require_all_strata`. Confirmed both `eval_corpus_v1.json` (3 tasks/stratum) and `eval_synthetic_rankings_v1.json` (1 task/stratum including `syn-t4-standard` serving `syn-c7`) satisfy it cleanly.
- **`_score_task` & `verify_evaluator_against_synthetic` (`offline_eval.py`):** `_score_task` filters `qualifying = [entry for entry in ranking.ranked if entry.score >= budget.confidence_threshold]` prior to cap/token packing (`pre_cap_count = len(qualifying)`). Sibling check: `jev_policy.py:360,426` already filters both Jev selections and rules fallback at `>= task.confidence_threshold`. `verify_evaluator_against_synthetic` accepts optional `budget.confidence_threshold` (default `JEV_DEFAULT_CONFIDENCE_THRESHOLD = 0.30`). Extracted parsing/dataclass helpers into `_eval_helpers.py` (222 lines), keeping `offline_eval.py` at 471 lines.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | not applicable | Pure offline replay computation on immutable corpus snapshots. |
| 2 | Restore, rollback and migration rewind state | holds | Snapshot pinning unchanged (`verify_corpus_pin`). |
| 3 | Old binaries, old data, version fences | holds | Optional `confidence_threshold` in synthetic JSON `budget` preserves backwards compatibility with v1 fixture files while validating strict finite scores when set. |
| 4 | Every path to the same invariant | fixed here | Offline replay (`_score_task`), synthetic verification (`verify_evaluator_against_synthetic`), and online selection (`jev_policy.py`) all enforce `confidence_threshold`. |
| 5 | Concurrency, shutdown and cutoffs | holds | `confidence_threshold` gating runs consistently ahead of `candidate_count_cap` and `context_token_budget` packing. |
| 6 | Authority, identity and scope | holds | Blind label keys and rollout approval gate (`PROPOSED_PENDING_OWNER`) remain enforced. |
| 7 | Fail closed at limits and on the unknown | fixed here | Below-threshold scores are rejected from delivery; corpora missing `standard_served` or carrying non-positive `legacy_served_ids` fail closed (`INVALID_INPUT`). |
| 8 | What actually left, and to whom | holds | Only blinded `EvalTaskPrompt` views reach selectors. |
| 9 | The world outside the daemon | not applicable | Pure in-memory harness over JSON fixtures. |
| 10 | Evidence and oracles | fixed here | Tested `0.29` exclusion vs `0.30` inclusion in both `run_offline_replay` and `verify_evaluator_against_synthetic`, plus missing/mislabeled `standard_served` failures. |
| 11 | The document agrees with itself | fixed here | Code matches `docs/design/sp5-a-offline-eval-spec.md` §1 (`standard_served` mandatory) and §3.1 (`confidence_threshold = 0.30`). |

---

## Finding 8 — Codex #8 (P2): Coherent Atomic O6 Inventory Report Publication (`write_inventory_reports` & `verify_inventory_generation`)

### 1. Invariant
Publishing the coupled three-file inventory report set must stage and flush each file before replacing final destinations and bind child summaries cryptographically to their companion report bytes so readers can deterministically detect and reject partial, truncated, or mixed-generation states.

### 2. Sibling Sweep
Checked `scripts/inventory_sp5_catalog.py` (`write_inventory_reports`, added `verify_inventory_generation`), `docs/notes/sp5-fixtures/inventory_*.json`, `docs/design/sp5-b-license-import-inventory.md`, and `tests/domain/test_sp5_catalog_import.py`:
- **`write_inventory_reports`:** Computes SHA-256 digests of canonical `inventory_agency_agents_v1.json` and `inventory_local_skills_v1.json` bytes, records them in `decisions_report.summary["source_report_digests"]`, writes all 3 files via unique temp files in `output_dir` with `flush()` + `os.fsync(fd)`, and promotes via `os.replace` (`agency -> local -> decisions`) with `finally` temp cleanup.
- **`verify_inventory_generation`:** Reads all 3 files, parses JSON (failing closed with `BrainError(INTEGRITY_FAILURE)` on missing/truncated/invalid JSON), verifies exact SHA-256 match against `summary["source_report_digests"]`, and verifies matching `generated_at`. Integrated into `test_committed_o6_inventory_fixtures_consistency` over committed fixtures in `docs/notes/sp5-fixtures/`.
- **Doc sync (`docs/design/sp5-b-license-import-inventory.md`):** Updated §5 Lens #1 table row to document `fsync`-staged `os.replace` plus commit-point `source_report_digests` verification.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | fixed here | Each file is `fsync`ed on a temp path before `os.replace`, and `decisions` commits last carrying exact SHA-256 digests of both companion reports so any mid-publish crash is detectable by `verify_inventory_generation`. |
| 2 | Restore, rollback and migration rewind state | fixed here | Mixed old/new generation files (e.g., partial restore of one report) fail `verify_inventory_generation` (`INTEGRITY_FAILURE`). |
| 3 | Old binaries, old data, version fences | holds | `schema_version=1` preserved; extra `summary.source_report_digests` validated via canonical JSON. |
| 4 | Every path to the same invariant | holds | CLI (`main()` -> `write_inventory_reports`) and test suite (`verify_inventory_generation`) share the exact 3-file generation contract. |
| 5 | Concurrency, shutdown and cutoffs | holds | Temp files use `tempfile.mkstemp(..., dir=str(output_dir))` with guaranteed unlink on abort. |
| 6 | Authority, identity and scope | holds | Commit-point `decisions` links both read-only inventories and keeps all entries `PROPOSED`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Missing files, truncated JSON, timestamp skew, or digest mismatches raise `BrainError(INTEGRITY_FAILURE)`. |
| 8 | What actually left, and to whom | holds | Deterministic JSON bytes contain zero host usernames/paths or secrets. |
| 9 | The world outside the daemon | fixed here | Temp files created on the same filesystem (`output_dir`) so `os.replace` is atomic POSIX/Windows rename, with `os.fsync` durability before replacement. |
| 10 | Evidence and oracles | fixed here | Tested empty dir, truncated JSON, mixed old/new generation, clean rerun recovery, and committed fixture verification (`test_committed_o6_inventory_fixtures_consistency`). |
| 11 | The document agrees with itself | fixed here | Updated `docs/design/sp5-b-license-import-inventory.md` §5 Lens #1 to accurately describe staged atomic replace + linked generation digests. |
