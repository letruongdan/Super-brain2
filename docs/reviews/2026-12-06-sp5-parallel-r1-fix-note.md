# SP5 Parallel Prep — Independent Review Round 1 Remediation Fix Note

- **Branch:** `sp5_parallel_work`
- **Base SHA:** `bd4ef4bab7e0066589565de88935e0f97e6d683b`
- **Reviewed SHA:** `2be35a17012ccdee760df5ab044f890c5b0e75a2`
- **Reviewer:** Independent `research` subagent (`8def738d-a991-4a03-8c93-47e7834700e5`), `Verdict: CHANGES_REQUESTED` (`SP5-F1`..`SP5-F4` P1, `SP5-F5`..`SP5-F7` P2).

---

## Finding `SP5-F1` (P1) — Policy Admission & Outbound Safety on Active Peers in Conflict Review and Reactivation

1. **Invariant:** Every candidate and active peer admitted into overlap evaluation, reactivation conflict checking, or outbound provider payload construction must pass full policy admission (digest integrity, quarantine, owner match, policy quarantine digest, and holder tombstone) rather than relying solely on a boolean quarantine flag or workspace lineage.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/conflict_and_merge.py` (`run_conflict_review`): replaced `not item.quarantined` and owner check with `_lc.check_policy_admission(item, policy=policy) is None`, ensuring policy-quarantined digests, tombstoned lesson holders, digest-tampered records, and mismatched owners are never admitted into `overlapping` or passed outbound to `conflict_checker.check_conflict`.
   - `src/superbrain/domain/lessons/conflict_and_merge.py` (`reactivate_from_suspended`): updated `active_lessons` overlap check to enforce `_lc.check_policy_admission(item, policy=policy) is None` before evaluating `conditions_overlap`.
   - `src/superbrain/domain/lessons/conflict_and_merge.py` (`send_egress_lesson_batch`, `evaluate_lesson_egress`, `evaluate_lesson_lifecycle_oracle`): checked — `evaluate_serving_eligibility` already calls `_lc.check_policy_admission(lesson, policy=policy)` on every evaluated lesson (`holds`).
   - `src/superbrain/domain/selection/jev_policy.py` (`select`): checked — filters `c.active and not c.quarantined and c.pinned_selected` plus `_ok_lineage` (`repo_policies`, `owner_id`, `is_restricted(ref)`) (`holds` in SP5 selection boundary).
   - `tests/domain/test_sp5_lesson_conflict_merge.py`: updated `overlapping_other` digest in `test_conflicted_resolution_and_suspended_reactivation` and added `test_r1_f1_active_peer_policy_admission_blocks_tombstoned_quarantined_and_corrupt_peers` with positive and negative twins.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure synchronous domain evaluation; no disk journal writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Active peer admission reads live `LessonEgressPolicy` (`quarantined_digests`, `tombstoned_holders`, `owner_id`) on every call. |
| 3. Old binaries, old data, version fences | `not applicable` | No on-disk schema changes in this fix. |
| 4. Every path to the same invariant | `fixed here` | Both `run_conflict_review` and `reactivate_from_suspended` now invoke `_lc.check_policy_admission` on `active_lessons`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Pure stateless domain filtering without locks or background threads. |
| 6. Authority, identity and scope | `fixed here` | Active peers with wrong `owner_id`, tombstones, policy-quarantined digests, or corrupt `content_digest` are excluded identically to candidates. |
| 7. Fail closed at limits and on the unknown | `holds` | Invalid digests and restricted holders fail closed out of `overlapping` and Jev calls. |
| 8. What actually left, and to whom | `fixed here` | Policy-quarantined, tombstoned, and digest-corrupted active peers can no longer be sent outbound to `ConflictCheckerPort`. |
| 9. The world outside the daemon | `not applicable` | Pure domain checks against typed immutable snapshots; no external filesystem reads. |
| 10. Evidence and oracles | `fixed here` | Negative tests confirm 0 Jev invocations on restricted/corrupt peers while positive twin confirms clean active peer invokes Jev and blocks direct reactivation. |
| 11. The document agrees with itself | `holds` | Matches `docs/design/sp5-c-lesson-lifecycle-oracle.md` §3–§4 admission rules. |

---

## Finding `SP5-F2` (P1) — Pre-Supersession Merge Validation, Parent Confirmation Preservation, and Source Assignment

1. **Invariant:** Merging lessons must validate parent admission, digest integrity, transition authority, owner approval, and proof verification before superseding parents, preserve valid parent confirmation lineage only under owner merge approval, and assign empirical provenance strictly from verified proofs.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/conflict_and_merge.py` (`merge_lessons` + `_parent_confirmed_keys`): moved all validation (`check_policy_admission` on both parents, `require_transition(..., SUPERSEDED, actor)`, `resolve_store_id`, `validate_approval_tuple` on `probe`, `verify_lesson_proof`, and `_parent_confirmed_keys`) BEFORE `supersede_lesson`; added `policy` and `allow_proposed_taxonomy` parameters; required owner `approval` binding the merged `content_digest` when merging `user_confirmed` lessons; derived `merged_lesson.source` strictly from verified results (`TOOL_OBSERVED` iff `proof_res.verified and proof_res.measured_effective`, `USER_CONFIRMED` iff verified confirmation + valid merge approval, else `AGENT_REPORTED`).
   - `src/superbrain/domain/lessons/lifecycle.py` (`verify_and_queue_conflict_check`, `supersede_lesson`, `resolve_conflicted_lesson`): checked — `verify_and_queue_conflict_check` verifies before returning any `PENDING_CONFLICT_CHECK` transition and sets `source` from `ver.measured_effective`; `resolve_conflicted_lesson` validates `approval` before returning updated state (`holds`).
   - `docs/design/sp5-c-lesson-lifecycle-oracle.md`: updated §4 Merge Rules to document pre-supersession validation, merge-approval requirement for `user_confirmed` lineage, and strict verified `source` derivation.
   - `tests/domain/test_sp5_lesson_conflict_merge.py`: added `test_r1_f2_merge_validates_before_superseding_preserves_user_confirmed_and_blocks_unverified_tool` covering approved vs unapproved `USER_CONFIRMED` merge, unverified `TOOL_OBSERVED`, tampered parent digest, stale `trust_generation`, and `WORLD` `allow_proposed_taxonomy`.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | All checks, approval binding, and proof verification execute prior to superseding `lesson_a` and `lesson_b`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `merge_lessons` forwards `expected_store_id` and `current_trust_generation` across both merge approval and parent confirmation checks. |
| 3. Old binaries, old data, version fences | `not applicable` | Pure in-memory domain merge result; no persisted schema format changed. |
| 4. Every path to the same invariant | `fixed here` | Parent-bound `USER_CONFIRMED` lineage, `TOOL_OBSERVED` proofs, and proposed §19 taxonomies all obey identical pre-supersession validation and source derivation. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous function. |
| 6. Authority, identity and scope | `fixed here` | Owner merge `approval` binds new `(merged_lesson_id, 1, content_digest, store_id, trust_generation)`; parent confirmations validate against parent subjects and store/generation. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Unverified `TOOL_OBSERVED` proofs never stamp `EvidenceSource.TOOL_OBSERVED`; `allow_proposed_taxonomy=False` blocks proposed taxonomy verification. |
| 8. What actually left, and to whom | `holds` | Merge emits no outbound calls and preserves full `origin_lesson_ids`, `merged_from`, `lineage`, and `proof_lineage`. |
| 9. The world outside the daemon | `not applicable` | Pure domain logic with no external side effects. |
| 10. Evidence and oracles | `fixed here` | Positive and negative twins cover `USER_CONFIRMED` merge with/without approval, unverified tool proof, bad digest, stale trust generation, and `WORLD` toggle. |
| 11. The document agrees with itself | `fixed here` | `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 updated to match tightened merge contract. |

---

## Finding `SP5-F3` (P1) — Shared Deadline Enforcement Across Cache Hits, Queued Dispatches, and Allowlisted Step 6

1. **Invariant:** Every selection and provider-request execution path—including fresh calls, retries, cache hits, queued dispatches, and step-6 verification—must fail closed when the caller's shared deadline has elapsed.
2. **Sibling sweep:**
   - `src/superbrain/domain/selection/jev_policy.py` (`_run_remote_select`, `_step6_verify`, `select`, `send_allowlisted_request`): checked `self._clock.monotonic_ns() >= deadline_ns` before `_cache.get(...)` in `_run_remote_select`, inside `_step6_verify(..., deadline_ns=deadline_ns)` after policy verification (covering fresh, Request 2, cache-hit, and `dispatch_queued_select` calls), and at Step 6 after `_send_with_retry` inside `send_allowlisted_request`.
   - `src/superbrain/domain/selection/jev_policy.py` (`_send_with_retry`, `_dispatch_once`): checked — `_pre_send_stop_reason` checks `monotonic_ns() >= deadline_ns` before every attempt, and `_send_with_retry` checks `monotonic_ns() + backoff_ns >= deadline_ns` before advancing backoff clock (`holds`).
   - `tests/domain/test_sp5_jev_policy.py`: added `test_r1_f3_deadline_enforced_on_cache_hit_queued_and_allowlisted_step6` with positive and negative cache-hit twins plus expired queued dispatch and post-send allowlisted deadline breach.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Deadline enforcement on in-memory selection/accounting coordination. |
| 2. Restore, rollback and migration rewind state | `holds` | `_step6_verify` checks both live `policy_epoch` and `deadline_ns` after cache hits and remote responses. |
| 3. Old binaries, old data, version fences | `not applicable` | No persisted storage schema modified. |
| 4. Every path to the same invariant | `fixed here` | Cache hit path, `dispatch_queued_select`, `_step6_verify`, and `send_allowlisted_request` Step 6 now enforce `deadline_ns` identically to `_pre_send_stop_reason`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Monotonic shared `deadline_ns` cutoff holds even when cache hits or transport latency reaches the deadline during a call. |
| 6. Authority, identity and scope | `holds` | Policy authorization checks run prior to deadline bypasses and still dominate `JEV_DISABLED`/`POLICY_EPOCH_CHANGED`/`EGRESS_INELIGIBLE`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Exact boundary `monotonic_ns() >= deadline_ns` fails closed to `RULES` with `DEADLINE_EXCEEDED`. |
| 8. What actually left, and to whom | `holds` | Expired cache hits and queued calls trigger 0 transport invocations. |
| 9. The world outside the daemon | `not applicable` | Driven deterministically by injected `MonotonicClock`. |
| 10. Evidence and oracles | `fixed here` | Positive twin (`deadline_ns > now`) vs negative twin (`deadline_ns == now`) tested for cache hits, queued dispatch, and `send_allowlisted_request`. |
| 11. The document agrees with itself | `holds` | Matches `docs/design/sp5-a-offline-eval-spec.md` §4.4 deadline rules. |

---

## Finding `SP5-F4` (P1) — Fail-Closed License/Notice Parsing, Bundled Resource Verification, and Script Decision Gating

1. **Invariant:** Catalog license scanning and export eligibility must fail closed on unrecognized license or notice text, unverified per-resource provenance, and unresolved script high-risk gates rather than promoting inherited skill licenses or suppressing decision items.
2. **Sibling sweep:**
   - `scripts/inventory_sp5_catalog.py` (`_classify_license_file_bytes`, `_detect_skill_license`, `_build_entry`, `_build_decisions_report`): added SPDX header and GPL/LGPL/AGPL/CC-BY-NC/Unlicense/CC0/OFL detection; converted `None` results on local/ancestor/bundled `LICENSE*` files into explicit `_UNRECOGNIZED_LABEL` (`UNKNOWN`/`CONFLICTING` + `unrecognized_license_file_text`) instead of skipping; checked `NOTICE*` and `*third_party*` files for restricted/unverified terms; stopped inheriting `LicenseStatus.VERIFIED` onto arbitrary bundled non-license files without matching `SPDX-License-Identifier:` (falling back to `INHERITED_PACK` + `bundled_resource_license_unverified`); removed the `contains_scripts_requires_high_risk_approval` filter from both `needs_decision` and `_build_decisions_report`.
   - `src/superbrain/domain/catalog/import_validator.py`: checked — `_classify_single_license` and `validate_import_candidate` already fail closed on `LicenseStatus.INHERITED_PACK` for `ScopeKind.PUBLIC` and treat unknown/unrecognized SPDX as `UNKNOWN_FAIL_CLOSED` (`holds`).
   - Regenerated `docs/notes/sp5-fixtures/inventory_agency_agents_v1.json` (448), `inventory_local_skills_v1.json` (190; `sp6_public_export_eligible_count=1` text-only `hermes_skills:creative/humanizer`; `entries_needing_decision=189`), and `inventory_decisions_needed_v1.json` (20 `PROPOSED` groups covering 637 entries); updated `docs/design/sp5-b-license-import-inventory.md` counts.
   - `tests/domain/test_sp5_catalog_import.py`: updated committed fixture invariants and added `test_scanner_fails_closed_on_unrecognized_license_notices_and_unverified_assets`.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Read-only local scanner regenerating JSON fixtures. |
| 2. Restore, rollback and migration rewind state | `holds` | `ImportValidationResult` and `SkillRef` keep `revision_epoch` and `trust_generation` invariants untouched. |
| 3. Old binaries, old data, version fences | `holds` | `CATALOG_SCHEMA_VERSION = 1` preserved across all regenerated inventory fixtures. |
| 4. Every path to the same invariant | `fixed here` | Unrecognized `LICENSE*` fail-closed handling applied uniformly across local skill dir, enclosing ancestor scan, and bundled resource scan; `needs_decision` and `_build_decisions_report` share identical gap gating. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Read-only bounded directory walk with cycle detection unchanged. |
| 6. Authority, identity and scope | `fixed here` | Arbitrary bundled files no longer inherit `LicenseStatus.VERIFIED`; script-bearing bundles require high-risk approval decision before eligibility. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Unrecognized license text, non-matching/restricted `NOTICE`/`*third_party*` files, unverified bundled resources, and scripts all fail closed into `PROPOSED` decisions. |
| 8. What actually left, and to whom | `holds` | All 3 regenerated inventory JSONs remain scrubbed of `C:\Users\...` paths and raw sync UUIDs (verified by tests). |
| 9. The world outside the daemon | `holds` | Read-only `Path.read_bytes()` inspection; zero scripts executed (`scripts_executed: false`). |
| 10. Evidence and oracles | `fixed here` | Added negative twins for unrecognized `LICENSE`, GPL `THIRD_PARTY_NOTICES`, unverified `.html` asset, and scripted skill vs positive SPDX-header text-only twin. |
| 11. The document agrees with itself | `fixed here` | `docs/design/sp5-b-license-import-inventory.md` totals (`448`, `190`, `637`, `20` `PROPOSED`, `1` SP6-eligible) match JSON fixtures 1-to-1. |

---

## Finding `SP5-F5` (P2) — Write-Once `delivery_id` Finalization and Request 2 `RERANK` Score Replacement

1. **Invariant:** A finalized selection `Delivery` is write-once per `delivery_id`, and a successful second-pass rerank must overwrite and replace first-pass selection scores across the entire reranked candidate subset so deselected items cannot survive on stale first-pass scores.
2. **Sibling sweep:**
   - `src/superbrain/domain/selection/jev_policy.py` (`select`, `_finalize`, `_run_remote_select`): rejected duplicate `task.delivery_id in self._finalized_deliveries` in both `select()` (before snapshot/transport work) and `_finalize()` (`BrainError(INVALID_INPUT)`); updated Request 2 `RERANK` handling to strip every `cid in rerank_ids` from `selected_ids` and `jev_scores` before inserting `reranked` and `rr_scores`.
   - `src/superbrain/domain/selection/jev_policy.py` (`dispatch_queued_select`, `on_late_response`): checked — `dispatch_queued_select` delegates to `select()` so duplicate queued dispatch hits the same `delivery_id` guard; `on_late_response` reads `_finalized_deliveries` digest only without writing (`holds`).
   - `tests/domain/test_sp5_jev_policy.py`: added `test_r1_f5_delivery_id_immutable_and_rerank_drops_omitted_skills`.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory stub engine state. |
| 2. Restore, rollback and migration rewind state | `holds` | `delivery_id` uniqueness and digest immutability hold alongside `on_late_response`. |
| 3. Old binaries, old data, version fences | `not applicable` | No persisted format change. |
| 4. Every path to the same invariant | `fixed here` | Both `select()` and `dispatch_queued_select()` (and `_finalize()`) refuse duplicate `delivery_id` writes. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Late responses and Request 2 timeouts still preserve Request 1 results when `parsed2 is None`. |
| 6. Authority, identity and scope | `holds` | Request 2 only affects `rerank_ids`, preserving non-reranked lessons/items and local-only items cleanly. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Duplicate `delivery_id` raises `INVALID_INPUT` prior to any transport dispatch; omitted reranked skills cannot linger via stale Request 1 confidence. |
| 8. What actually left, and to whom | `holds` | Outbound payload allowlist untouched. |
| 9. The world outside the daemon | `not applicable` | In-memory engine state only. |
| 10. Evidence and oracles | `fixed here` | Tested Request 2 dropping a 0.92-confidence Request 1 skill while keeping reranked skill + non-reranked lesson, plus duplicate `select()` and `dispatch_queued_select()` rejection. |
| 11. The document agrees with itself | `holds` | Matches `SelectionDelivery` immutability docstring and §9 Request 2 semantics. |

---

## Finding `SP5-F6` (P2) — Dormant Reactivation Claim-Type and Admission Alignment

1. **Invariant:** Dormant lesson reactivation and candidate verification paths must enforce the exact evidence-channel restrictions, quarantine flags, and content-digest invariants required by the lifecycle transition table.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/lifecycle.py` (`reactivate_from_dormant`, `verify_and_queue_conflict_check`): added `check_policy_admission(lesson, policy=policy)` and `expected_store_id`/`policy.store_id` resolution, rejected `EvidenceSource.USER_CONFIRMED` when `lesson.claim_type is ClaimType.TECHNICAL` (`dormant technical lesson reactivation requires tool_observed evidence`), and forwarded `allow_proposed_taxonomy` to `verify_lesson_proof`; added `lesson.quarantined` guard in `verify_and_queue_conflict_check`.
   - `src/superbrain/domain/lessons/lifecycle.py` (`verify_lesson_proof`, `evaluate_serving_eligibility`): checked — `verify_lesson_proof` retains `TECHNICAL` + `USER_CONFIRMED` initial verification as `agreement_only=True` per §8.2 (for `CANDIDATE -> VERIFIED`), while dormant reactivation enforces §8.3–§8.4 (`TRANSITION_TABLE` row `DORMANT -> PENDING_CONFLICT_CHECK`).
   - `docs/design/sp5-c-lesson-lifecycle-oracle.md`: clarified row `dormant -> pending_conflict_check` in §2 table.
   - `tests/domain/test_sp5_lesson_lifecycle.py`: added `test_r1_f6_dormant_reactivation_rejects_technical_user_confirmed_quarantine_and_bad_digest`.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure transition oracle returning immutable `(LessonRecord, LessonLedgerEntry)`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `reactivate_from_dormant` binds `store_id` and `current_trust_generation` cleanly. |
| 3. Old binaries, old data, version fences | `not applicable` | No persisted schema format changed. |
| 4. Every path to the same invariant | `fixed here` | `reactivate_from_dormant` and `verify_and_queue_conflict_check` enforce quarantine and digest integrity consistently with `reactivate_from_suspended` and `run_conflict_review`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Synchronous domain checks only. |
| 6. Authority, identity and scope | `fixed here` | Technical dormant lessons cannot bypass empirical proof via `user_confirmed`; quarantined/tampered dormant lessons fail closed. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Quarantined, digest-mismatched, or disallowed `user_confirmed` reactivation attempts fail closed with `INVALID_INPUT` / `ineligible_quarantined`. |
| 8. What actually left, and to whom | `holds` | Reactivation stops at `PENDING_CONFLICT_CHECK` (`serving_eligible=False`), emitting no outbound calls. |
| 9. The world outside the daemon | `not applicable` | Pure domain transition logic. |
| 10. Evidence and oracles | `fixed here` | Tested negative twins (`TECHNICAL` + `USER_CONFIRMED`, quarantined, tampered digest) and positive twins (`TECHNICAL` + `TOOL_OBSERVED`, `PREFERENCE` + `USER_CONFIRMED`). |
| 11. The document agrees with itself | `fixed here` | Code now matches `TRANSITION_TABLE` L94 and `docs/design/sp5-c-lesson-lifecycle-oracle.md` L81. |

---

## Finding `SP5-F7` (P2) — Corpus Provenance Pin Coverage and Valid In-Branch Design Cross-References

1. **Invariant:** Integrity snapshot pins must bind all provenance and inclusion metadata of the pinned dataset, and specification links inside committed documents must never target missing repository paths.
2. **Sibling sweep:**
   - `src/superbrain/domain/selection/offline_eval.py` (`compute_corpus_pin`): bound `"data_source": corpus.data_source` and `"inclusion_criteria": dict(corpus.inclusion_criteria)` into `canonical_digest("sp5-eval-snapshot-v1", ...)`.
   - `docs/notes/sp5-fixtures/eval_corpus_v1.json` and `docs/notes/sp5-fixtures/eval_synthetic_rankings_v1.json`: recomputed and pinned `snapshot_digest` over updated canonical inputs.
   - `docs/design/sp5-a-offline-eval-spec.md`, `docs/design/sp5-b-license-import-inventory.md`, and `docs/design/sp5-c-lesson-lifecycle-oracle.md`: removed broken relative links to `../superpowers/plans/2026-12-06-sp5-parallel-work.md`; audited all remaining markdown relative links in all three docs (`system-design.md`, `parallel-development.md`, fixture JSONs, and `src/`/`scripts/` paths all resolve inside the branch).
   - `tests/domain/test_sp5_offline_eval.py`: added tamper tests mutating `data_source` and `inclusion_criteria` to confirm `ErrorCode.INTEGRITY_FAILURE`.
3. **Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Read-only digest calculation over static fixtures. |
| 2. Restore, rollback and migration rewind state | `holds` | Version strings and provenance digests remain pinned together. |
| 3. Old binaries, old data, version fences | `fixed here` | Provenance fields (`data_source`, `inclusion_criteria`) cannot be altered silently without breaking `snapshot_digest`. |
| 4. Every path to the same invariant | `fixed here` | Both `eval_corpus_v1.json` and the embedded corpus in `eval_synthetic_rankings_v1.json` share `compute_corpus_pin`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Pure synchronous digest computation. |
| 6. Authority, identity and scope | `holds` | Unpinned or mismatched snapshots fail closed in `run_offline_replay`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Tampering with `data_source` or `inclusion_criteria` raises `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | `holds` | Corpus provenance contains no local paths, raw transcripts, or secrets. |
| 9. The world outside the daemon | `not applicable` | Deterministic JSON canonical hashing. |
| 10. Evidence and oracles | `fixed here` | Added negative tamper tests on both `data_source` and `inclusion_criteria` alongside valid pin positive checks. |
| 11. The document agrees with itself | `fixed here` | All three SP5 design documents have valid in-branch relative links and match `compute_corpus_pin` behavior. |
