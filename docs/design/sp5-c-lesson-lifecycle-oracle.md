# SP5 Stream C · Lesson Lifecycle, Proof Taxonomy, Conflict Review, Merge & Egress Revocation Oracle

**Baseline:** SP2 `bd4ef4b`  
**Owner:** `lesson-builder` (SP5 Stream C)  
**Spec References:** [System Design Rev 22](../superpowers/specs/2026-10-30-super-brain2-system-design.md) (§5.3, §8.1–8.5, §9, §11.3, §14.2, §19, §20 cases 10–11) · SP5 Parallel Work Plan (`2026-12-06-sp5-parallel-work.md`, Section C)

> **Scope & Operational Defaults:**  
> - **Jev is optional and default `OFF`** (§9). All local filtering and disjoint Conflict Review operate without Jev.  
> - **Structured Data Guideline (SP3–SP6):** Domain outputs use typed frozen dataclasses with canonical `.to_dict()` JSON serialization for read-only consumption above `domain`.  
> - **Pending §19 Decisions:** Items whose rules are deferred to owner sign-off in §19 (`world` proof taxonomy, `successful_strategy` proof taxonomy, merge synthesis / resolution policy, and holdout/staleness `dormant` thresholds) are marked **`PROPOSED / pending owner approval`** and fail closed by default (`allow_proposed_taxonomy=False`).

---

## 1. Lesson Data Model & Channel-Assigned Evidence Source (§5.3, §8.1–8.2)

### 1.1 Lesson Classification
- `kind` (§5.3): `world | experience | belief`
- `claim_type` (§5.3, §8.2): `technical | preference`
- `taxonomy_kind` (§8.1–8.2, §19):
  - `bugfix` (pinned: `experience` + `technical`, error-to-fix pair with red→green verification)
  - `preference_confirmation` (pinned: `belief` or `experience` with `claim_type=preference`, or explicit agreement-only `technical` confirmation)
  - `world` (**`PROPOSED / pending owner approval`** per §8.2 & §19)
  - `successful_strategy` (**`PROPOSED / pending owner approval`** per §8.1–8.2 & §19)

### 1.2 Server-Assigned `source` by Ingestion Channel (§8.2, §20 Case 11)
The server derives `source` strictly from the ingestion channel and host/gate verification. Any client-supplied `source` or `client_claimed_source` is ignored/overridden (and forbidden in raw wire payloads).

| Ingestion Channel | Gate / Verification State | Server-Assigned `source` | `source_verification` | Eligible to Verify Lesson? |
|---|---|---|---|---|
| `capture_adapter` | Valid registered `NativeHostReceipt` matching `(harness_id, host_version, config_digest)` | `tool_observed` | `verified_host` | Yes, when proof fields bind subject & pass red→green checks |
| `capture_adapter` | Missing/stale `NativeHostReceipt` or Layer 2 `unknown` / `unsupported` | `tool_observed` | `unverified` | **No** (fail closed: `rejected_unverified_host`) |
| `submit_episode` | Always, regardless of client claims | `agent_reported` | `unavailable` | **Never** (even if repeated across N tasks/sessions) |
| `approval_gate` (`brain lesson confirm`) | Valid `ApprovalReceipt` (`action="lesson_confirm"`) binding `(store_id, owner_id, trust_generation, lesson_id, lesson_revision, lesson_revision_epoch, content_digest)` | `user_confirmed` | `verified_host` | Yes for `preference`; for `technical`, verifies as `measured_effective=False` (`agreement_only`) |

### 1.3 Proof Taxonomy & Independence Rules (§8.2, §19)
1. **Pinned `bugfix` (`tool_observed`):** Requires all of:
   - `lesson_id` and `lesson_revision` bound to the exact target lesson (or verified merged parent in `provenance.merged_from`);
   - `claim_criterion`: non-empty criterion being proved;
   - `task_id`, normalized HMAC `session_ref` (`sha256:<64hex>`), and `source_snapshot_id`;
   - `red_run`: `CommandObservation(command, exit_code != 0, output_digest, recorded_at, snapshot_digest)`;
   - `intervening_change`: `InterveningChange(change_digest, changed_at, before_snapshot_digest, after_snapshot_digest)` with `red_run.recorded_at < changed_at <= green_run.recorded_at`, matching snapshot chain `before == red.snapshot_digest`, `after == green.snapshot_digest`, and `before != after`;
   - `green_run`: `CommandObservation(command, exit_code == 0, output_digest, recorded_at, snapshot_digest)` with **exact same** `command == red_run.command`;
   - `conclusion_scope`: valid `ApplicabilityCondition` consistent with the lesson.
2. **Pinned `user_confirmed`:** Requires valid `LessonApprovalEvidence` matching `(store_id, owner_id, trust_generation, action="lesson_confirm", lesson_id, lesson_revision, lesson_revision_epoch, content_digest)`. Both the outer proof `(lesson_id, lesson_revision)` and nested `proof.approval.(lesson_id, lesson_revision, lesson_revision_epoch)` must bind to the lesson (or verified ancestor in `provenance.merged_from` / `merged_from_epochs`) with no multi-proof masking.
   - `claim_type=preference` → verified (`measured_effective=False`).
   - `claim_type=technical` → verified as **user agreement only** (`measured_effective=False`, `reason_code="verified_user_confirmed_agreement_only"`); never recorded as empirically measured effective (§8.2).
3. **Proposed `world` (`PROPOSED / pending owner approval`, §19):**
   - *Proposed rule:* Requires `>= 2` independent `(task_id, session_ref, tool_observed)` observations across **distinct** tasks and sessions with `source_verification="verified_host"` and non-empty `observation_summary` + snapshot digest, OR explicit owner `user_confirmed` approval.
   - *Default runtime behavior:* With `allow_proposed_taxonomy=False` (fail-closed default), returns `verified=False` (`rejected_proposed_taxonomy_unapproved`).
4. **Proposed `successful_strategy` (`PROPOSED / pending owner approval`, §19):**
   - *Proposed rule:* Requires `>= 2` independent `(task_id, session_ref, tool_observed)` executions across **distinct** tasks and sessions with `source_verification="verified_host"` and `green_run.exit_code == 0` under matching `conclusion_scope`.
   - *Default runtime behavior:* With `allow_proposed_taxonomy=False` (fail-closed default), returns `verified=False` (`rejected_proposed_taxonomy_unapproved`).
5. **Independence Evaluation & Deduplication:**
   - Independence is evaluated strictly over unique `(task_id, session_ref_or_operator_gate, source)` tuples of **qualifying** proofs — never by `proof_id` count.
   - Multiple `proof_id`s sharing the same `(task_id, session_ref, source)` count as `1` independent episode.
   - `agent_reported` records contribute `0` independent proofs regardless of count or distinct tasks/sessions.
   - After merge, identical proofs (same `proof_digest`) are deduplicated in `proof_lineage` and shared `(task_id, session_ref, source)` keys are never double-counted.

---

## 2. Full Lesson State Transition Table (§8.3–8.5, §19)

All 9 lifecycle states: `candidate`, `verified`, `pending_conflict_check`, `active`, `conflicted`, `suspended`, `superseded`, `revoked`, `dormant`.

| From State | To State | Actor | Required Evidence | Applicability Conditions | Ledger Entry | Result & Serving / Policy Effect | Status |
|---|---|---|---|---|---|---|---|
| `(none)` | `candidate` | `principal` (`submit_episode`), `system:worker:reflection`, `system:worker:skill-review` | Privacy-filtered lesson content, server-assigned `source` (`agent_reported` by default), task `LineageSet` | Non-empty normalized `ApplicabilityCondition` | `lesson.created` | Lesson stored at `candidate`; unverified; `serving_eligible=False` | Pinned (§8.1) |
| `candidate` | `verified` | `system:verifier` (`tool_observed`) or `user:cli` / `review_web` (`user_confirmed`) | Valid `tool_observed` proof (`verified_host`) OR valid `ApprovalReceipt(lesson_confirm)` matching full subject tuple | Valid `ApplicabilityCondition` matching `conclusion_scope` | `lesson.verified` | Lesson verified (`measured_effective` true only for `tool_observed`); `serving_eligible=False` until Conflict Review | Pinned (§8.2) |
| `verified` | `pending_conflict_check` | `system:worker:conflict-review` | Prior `verified` status; proof/approval binding intact | Canonical `ApplicabilityCondition` ready for overlap scan | `lesson.conflict_check_queued` | Queued for first-time Conflict Review before serving; `serving_eligible=False` | Pinned (§8.3) |
| `pending_conflict_check` | `active` | `system:worker:conflict-review` | **(a)** Rules: zero overlapping `active` lessons; OR **(b)** Jev ON + `provider_egress` allowed for candidate and all overlapping active lessons + Jev `conflicts=False` | Disjoint from all `active` lessons, or Jev-cleared on overlapping condition `C` | `lesson.activated` | `conflict_review_passed=True`; `conflict_checked_epoch=policy_epoch`; `serving_eligible=True` | Pinned (§8.3) |
| `pending_conflict_check` | `pending_conflict_check` | `system:worker:conflict-review` | Rules-only fallback (Jev OFF, Jev error/timeout/invalid, or `provider_egress` denied on candidate or any overlapping lesson) | Overlaps `>= 1` `active` lesson | *(none / trace `conflict.held_rules_overlap`)* | Fail closed: stays `pending_conflict_check`; **never silently passed**; existing `active` lessons stay `active`; `serving_eligible=False` | Pinned (§8.3) |
| `pending_conflict_check` | `conflicted` | `system:worker:conflict-review` (with Jev verdict) | Jev ON + egress allowed for both lessons + Jev reports `conflicts=True` on intersection `C` | Overlaps `>= 1` `active` lesson on `C` | `lesson.conflicted` | **Only NEW lesson** becomes `conflicted` (awaiting review); existing `active` lesson remains `active`; `serving_eligible=False` | Pinned (§8.3) |
| `conflicted` | `active` | `user:cli` / `review_web` (owner) | Valid `ApprovalReceipt(action="approve")` binding `(store_id, owner_id, trust_generation, lesson_id, revision, revision_epoch, resulting content_digest)` plus distinct `confirm_approval(action="lesson_confirm")` binding `(..., revision_epoch, narrowed content_digest)` whenever narrowing a `user_confirmed` (or mixed `user_confirmed`) lesson | Applicability narrowed within original scope (or owner explicitly overrides conflict) | `lesson.conflict_resolved_activated` | `conflict_review_passed=True`; `serving_eligible=True` | `PROPOSED / pending owner approval` (§8.3, §19) |
| `conflicted` | `suspended` | `user:cli` / `review_web` or `system:policy` | Owner decision (`action in {"reject", "policy_change"}`) or policy hold | Any | `lesson.suspended` | Held pending review; `serving_eligible=False` | `PROPOSED / pending owner approval` (§8.3, §19) |
| `conflicted` | `superseded` | `user:cli` / `review_web` | Owner approval (`action in {"approve", "reject"}`) choosing existing or merged replacement (`superseded_by`) | Any | `lesson.superseded` | Terminal; replaced by `superseded_by`; `serving_eligible=False` | `PROPOSED / pending owner approval` (§8.3, §19) |
| `conflicted` | `revoked` | `user:cli` / `review_web` or `system:policy` | Owner revoke approval (`action in {"reject", "policy_change"}`) or quarantine/policy finding | Any | `lesson.revoked` | Terminal; `policy_epoch` increments; `serving_eligible=False` | Pinned (§8.3, §9, §14.2) |
| `active` | `suspended` | `user:cli` / `review_web` or `system:policy` | Owner suspension approval or temporary policy hold | Any | `lesson.suspended` | Temporarily withdrawn; `serving_eligible=False` | `PROPOSED / pending owner approval` (§8.3, §19) |
| `suspended` | `active` | `user:cli` / `review_web` | Owner reactivation `ApprovalReceipt(action="approve")` + verification that applicability is unchanged and no new unreviewed active conflict exists | No unreviewed overlap with newer `active` lessons (else route via `pending_conflict_check`) | `lesson.reactivated` | Restored to `active`; `serving_eligible=True` | `PROPOSED / pending owner approval` (§8.3, §19) |
| `suspended` | `pending_conflict_check` | `user:cli` / `review_web` | Owner reactivation request when applicability changed or new active lessons arrived while suspended | Re-evaluated against current `active` set | `lesson.conflict_check_queued` | Re-enters Conflict Review; `serving_eligible=False` until cleared | `PROPOSED / pending owner approval` (§8.3, §19) |
| `active` | `dormant` | `system:worker:measurement` or `user:cli` | Holdout shows harm (§8.4, rules in SP6) or staleness rule | Any | `lesson.demoted_dormant` | Demoted; `serving_eligible=False`; `conflict_review_passed=False` (must re-pass on reactivation) | Pinned (§8.4); thresholds `PROPOSED / pending owner approval` (§19 / SP6) |
| `dormant` | `pending_conflict_check` | `system:verifier` or `user:cli` | **New independent evidence** (`tool_observed` for any claim type, or `user_confirmed` strictly for `claim_type=preference`; technical lessons reject `user_confirmed` reactivation) plus valid resulting `proof_lineage` re-verification | Valid `ApplicabilityCondition`; passes policy admission & digest integrity | `lesson.reactivation_queued` | Re-enters `pending_conflict_check` (never jumps directly to `active`); `serving_eligible=False` | Pinned (§8.3–8.4) |
| `verified` / `pending_conflict_check` / `active` / `conflicted` / `suspended` / `dormant` | `superseded` | `user:cli` / `review_web` or merge operator | Replacement lesson ID (`superseded_by`) + merge/replacement `ApprovalReceipt` (when required) | Replacement covers or merges scope | `lesson.superseded` | Terminal; `superseded_by` recorded; `serving_eligible=False` | Merge policy `PROPOSED / pending owner approval` (§8.5, §19) |
| `candidate` / `verified` / `pending_conflict_check` / `active` / `conflicted` / `suspended` / `dormant` | `revoked` | `user:cli` / `review_web` or `system:policy` | Revocation `ApprovalReceipt` or privacy/quarantine enforcement | Any | `lesson.revoked` | Terminal; `policy_epoch` increments; invalidates caches; `serving_eligible=False` | Pinned (§8.3, §9, §14.2) |

### 2.1 Explicit Forbidden Transitions (Fail Closed)
- `candidate -> active` or `candidate -> pending_conflict_check`: **Forbidden** (cannot bypass proof verification).
- `candidate -> verified` with `agent_reported` evidence (1 or N times): **Forbidden**.
- `verified -> active`: **Forbidden** (first serving MUST pass Conflict Review via `pending_conflict_check`, §8.3).
- `pending_conflict_check -> active` under rules-only fallback when an overlapping `active` lesson exists: **Forbidden** (must remain `pending_conflict_check`).
- `dormant -> active`: **Forbidden** (must provide new evidence and pass through `pending_conflict_check` first, §8.3–8.4).
- `revoked -> *` and `superseded -> *`: **Forbidden** (terminal states; cannot be revived or superseded again).
- Merging a `revoked` or `superseded` lesson, or across differing `owner_id`s: **Forbidden**.

---

## 3. Three Independent Assertions Oracle

The oracle exposes and evaluates three distinct, non-conflated assertions:

1. **`ProofVerificationResult`** — answers *only* whether evidence meets verification criteria:
   - `verified: bool`, `reason_code: str`, `independent_proof_count: int`, `unique_independence_keys: tuple[tuple[str, str, str], ...]`, `measured_effective: bool`, `agreement_only: bool`, `resulting_state_hint: LessonState`.
   - `agent_reported` (single or repeated) always yields `verified=False`, `independent_proof_count=0`.
2. **`ConflictReviewResult`** — answers *only* the Conflict Review outcome against active lessons:
   - `outcome: ConflictReviewOutcome` (`passed | conflicted | pending_rules_overlap | not_run_unverified`), `passed: bool`, `mode: ConflictReviewMode`, `overlapping_lesson_ids`, `conflicting_lesson_ids`, `resulting_state`, `jev_invocations`, `reason_code`.
   - Disjoint conditions pass via rules (`jev_invocations=0`). Overlapping conditions under Jev-off or egress-denied stay `pending_conflict_check` (`passed=False`). Overlapping conflict via Jev moves only the new lesson to `conflicted` while existing `active` lesson remains `active`.
3. **`ServingEligibilityResult` & `EgressEligibilityResult`** — answer *only* local serving eligibility vs outbound provider egress eligibility right now:
   - `ServingEligibilityResult`: `eligible: bool`, `reason_code: str`, `lesson_state: LessonState`, `conflict_review_passed: bool`, `quarantined: bool`.
   - `EgressEligibilityResult`: `eligible: bool`, `reason_code: str`, `policy_epoch: int`, `blocked_repo_ids: tuple[str, ...]`.
   - Local serving requires `state == active`, `conflict_review_passed == True`, `quarantined == False`, matching owner, and absence from policy quarantine/tombstone sets.
   - Egress eligibility additionally requires `unknown_source == False`, non-empty `lineage`, and **every** `LineageRef` in `lineage` belonging to `policy.owner_id` with `repo_policies[ref.repo_id].provider_egress_enabled == True` and no restriction.

---

## 4. Merge Rules (`PROPOSED / pending owner approval`) & Egress Revocation Contract (§8.5, §14.2, §19)

1. **Merge Provenance, Source Lineage & Proof Lineage:**
   - Merging two distinct lessons `A` and `B` of the same `owner_id` (neither `revoked` nor `superseded`) produces a new merged lesson `M`:
     - `provenance.origin_lesson_ids`: sorted union of `A` and `B`'s origin IDs plus `{A.lesson_id, B.lesson_id}` (transitive closure across multi-hop merges such as `merge(merge(A, B), C)`, `merge(merge(A, B), merge(C, D))`, and shared-ancestor diamonds `merge(merge(A, B), merge(A, C))`, ensuring every ID in `merged_from` remains present in `origin_lesson_ids` and no ancestor ID is reused).
     - `provenance.merged_from` and `provenance.merged_from_epochs`: sorted unions of `(lesson_id, revision, content_digest)` and `(lesson_id, revision, revision_epoch)` direct and ancestor parent tuples covering every `merged_from` key (cross-parent conflicts or missing parent epochs fail closed).
     - `provenance.merge_rule_status`: `"owner_approved"` when merge `approval` is supplied and verified, else `"proposed_pending_owner_approval"`.
     - `lineage`: monotonic union `A.lineage | B.lineage` (never drops a source); `unknown_source = A.unknown_source or B.unknown_source`.
     - `proof_lineage`: deduplicated by `proof_digest` (identical proofs retained once; conflicting `proof_id` with differing digest fails closed with `INVALID_INPUT`). Independent episode counting still deduplicates by `(task_id, session_ref, source)`.
   - Prior to superseding `A` and `B`, validate parent policy admission (`quarantined`, `content_digest`, `owner_id`, `quarantined_digests`, `tombstoned_holders`, live `(store_id, trust_generation)` on active `user_confirmed` lessons), parent `SUPERSEDED` transition eligibility, mandatory live `(store_id, trust_generation)` context, optional merge `approval`, foreign-branch rejection (`rejected_foreign_branch_proof` across both `USER_CONFIRMED` and empirical parent proofs), and proof verification (`verify_lesson_proof`, failing closed on invalid/stale non-direct `USER_CONFIRMED` proofs before any empirical `tool_observed`/`world`/`successful_strategy` fallback). Direct parent and ancestor `USER_CONFIRMED` confirmations (`merged_from` / `merged_from_epochs`) are validated **unconditionally per branch** against `(lesson_id, lesson_revision, lesson_revision_epoch, content_digest, owner_id, store_id, trust_generation)` regardless of parent `source` so neither a valid branch nor a `tool_observed` label on a mixed parent can mask stale/invalid ancestor confirmations; merging verified `user_confirmed` parents ALWAYS requires an owner merge `approval` binding the merged `content_digest`. Serving (`evaluate_serving_eligibility`), egress (`evaluate_lesson_egress` / `send_egress_lesson_batch(..., merge_approvals=...)`), conflict resolution (`resolve_conflicted_lesson`), suspended reactivation (`reactivate_from_suspended`), and oracle reassessment (`verify_lesson_proof` / `evaluate_lesson_lifecycle_oracle` / `run_conflict_review`) all require and validate the referenced `merge_approval` receipt for ancestor `USER_CONFIRMED` lineage (unless superseded by a valid live direct confirmation) and keep `serving_eligibility` / `egress_eligibility` denied (`False`) whenever `not proof_res.verified`. `source` on `M` is derived strictly from verified proof results (`tool_observed` only if empirically verified, `user_confirmed` only if validly confirmed + merge-approved, else `agent_reported` at `candidate`).
   - `A` and `B` transition to `superseded` (`superseded_by=M.lesson_id`).
   - `M` enters `pending_conflict_check` (when verified) with `conflict_review_passed=False` so merged content/applicability cannot bypass Conflict Review.
2. **Egress Revocation & Outbound Allowlist (Lens #6, #7, #8, #10):**
   - Conflict Review runs `verify_lesson_proof` unconditionally for every `candidate` (not only `user_confirmed`), and evaluates live policy dynamically via `policy_provider` (when supplied) before every `ConflictCheckerPort.check_conflict` invocation, before zero-overlap local activation (`policy_epoch`, `store_id`, `trust_generation`, admission), across **all** overlapping peers immediately before Jev-cleared activation in `run_conflict_review`, and immediately before `EgressReceiverPort.send_batch` in `send_egress_lesson_batch`.
   - If `provider_egress` is revoked on **even one** source in `M.lineage` (e.g., `R2` disabled while `R1` remains enabled), `M` fails `evaluate_lesson_egress` and is **excluded** from the outbound payload (kept local-only for rules scoring per §9 step 4).
   - Unaffected `active` lessons (e.g., positive twin `L3` from `R3`) remain egress-eligible and **are included** in the next outbound batch dispatched to `EgressReceiverPort` (`FakeEgressReceiver` in tests).
   - Outbound payloads (`OutboundEgressBatch` / `JevConflictPayload`) strictly follow §14.2 allowlists: ephemeral `candidate_ref`, filtered `l0_text`, and sanitized `applicability` only; both `l0_summary` and every `applicability` field are scanned case-insensitively before egress for `<private>`, `sha256:`, and internal/lineage tokens (`lesson_id`, `repo_id`, `owner_id`, `store_id`, `task_id`, `session_ref`, `proof_id`, `source_snapshot_id`, `origin_lesson_ids`, `merged_from`, `approval_id`).
   - All activation paths (`run_conflict_review`, `resolve_conflicted_lesson`, `reactivate_from_suspended`) enforce policy ownership, `quarantined_digests`, `tombstoned_holders`, `quarantined`, and `content_digest` integrity before reaching `active`. When `resolve_conflicted_lesson` narrows applicability on a `USER_CONFIRMED` (or mixed `USER_CONFIRMED`) lesson (`target_digest != lesson.content_digest`), it additionally requires a distinct `confirm_approval(action="lesson_confirm")` binding the narrowed `content_digest` and re-binds the lesson's direct confirmation proof (plus `merge_approval_id` when merged) so downstream serving, egress, batch dispatch, suspended reactivation, merge, and oracle reassessment admit the narrowed `ACTIVE` lesson while still failing closed on stale `trust_generation` or missing approval.
   - If zero lessons are egress-eligible or `jev_enabled=False`, **0 calls** are dispatched to `EgressReceiverPort`.

---

## 5. 11-Lens Self-Check Summary (Design Alignment)

| Lens | Check in Stream C |
|---|---|
| 1. Crash between durable steps | Pure domain functions emit immutable `LessonRecord` + `LessonLedgerEntry` metadata pairs for atomic persistence; policy authority lives separately in `LessonEgressPolicy`. |
| 2. Restore / rollback / migration | `LessonApprovalEvidence` binds `trust_generation`, `store_id`, and mandatory `lesson_revision_epoch`; `LessonRecord` carries `revision_epoch` and `LessonProvenance.merged_from_epochs` covers every `merged_from` entry; `run_conflict_review` diffs full `peer_identity_key = (lesson_id, revision, revision_epoch, content_digest)`; egress checks read live policy snapshot, never cached booleans. |
| 3. Version fences | Pure SP5-C v1 domain model (no pre-existing persisted lesson store yet); fixtures carry explicit `schema_version`; `.to_dict()` and `proof_digest()` reflect the canonical v1 schema including `lesson_revision_epoch` and `merged_from_epochs` (future post-deployment format changes require a schema version bump and migration); unknown state/channel/taxonomy strings fail closed with `BrainError(INVALID_INPUT/UNSUPPORTED_VERSION)`. |
| 4. Every path to the same invariant | All transitions go through `TRANSITION_TABLE`; `ApplicabilityCondition` normalizes case/whitespace; `dormant` (including full resulting lineage check), `merged`, and `suspended` cannot skip Conflict Review when needed; egress checked in both Conflict Review and batch dispatch. |
| 5. Concurrency & cutoffs | Pure synchronous functions; Jev checker errors/timeouts fail closed to `pending_conflict_check` without swallowing errors silently. |
| 6. Authority, identity & scope | Server assigns `source` solely from channel; `LessonApprovalEvidence` requires full `(store_id, owner_id, trust_generation, action, lesson_id, lesson_revision, lesson_revision_epoch, content_digest)` with `expected_lesson_revision_epoch` mandatory; missing repo policy denies egress. |
| 7. Fail closed at limits / unknown | Unknown source, empty lineage, missing repo policy, unverified host, unapproved §19 taxonomy, over-limit collections, booleans-as-ints, and malformed Jev verdicts all fail closed. |
| 8. What actually left & to whom | Outbound Jev payloads contain only allowlisted `l0_text` + sanitized `applicability` + ephemeral `candidate_ref`; zero internal IDs/lineage/secrets leak; current policy re-checked right before send. |
| 9. World outside daemon | Pure domain only; no filesystem/network/subprocess execution; fixture data is strictly inert JSON. |
| 10. Evidence & oracles | Three independent assertions (`proof_verification`, `conflict_review`, `serving_eligibility`); every negative case has a positive twin (e.g., `L3` included when `Lm` excluded). |
| 11. Document agrees with itself | Transition table, §19 `PROPOSED` markers, Jev-off defaults, error/reason codes, fixtures, code, and tests share identical terminology and semantics. |
