# SP4-1 Unified Skill Review Admission, Shared Store v14 / Policy v11 Foundation & Stage-1 Fix Notes (`2026-12-07`)

**Status:** Stage-1 (`#308` `#1`–`#7`), Stage-2 (`#316` `#1`–`#10`), and Stage-1 Round-3 (`#322` `#1`) remediation complete.  
**Related:** [`2026-12-07-sp4-decisions-locked.md`](2026-12-07-sp4-decisions-locked.md) · [`tests/integration/test_sp4_review_admission.py`](../../tests/integration/test_sp4_review_admission.py)

---

## 1. Architecture Summary (`SP4-1`)

- **Hexagonal Boundaries (`src/superbrain/`):**
  - `ports/_skill_review_store.py`: `SkillReviewStorePort`, `SkillReviewPolicyPort`, `MAX_REVIEW_WINDOWS_PER_TASK = 2`, canonical event ordering key, and typed row records.
  - `domain/improvement/admission.py`: pure admission helpers, UTC day calculation, `has_w2_qualifying_signal`, and wire seam reason mapping.
  - `storage/`: `_skill_review_schema.py` (`v14` DDL + shared SP4-4 tables), `_skill_review_restore.py` (`SkillReviewRestoreStageHook`), `_skill_review_store.py` & `_skill_review_tx.py` & `skill_review.py` (`SkillReviewStoreAdapter`), `_policy_skill_review.py` (`v11` quota/invocations/locks + promotion grants), `_policy_skill_review_restore.py` (`SkillReviewPolicyRestoreStageHook`), `_policy_restore.py` (atomic `BEGIN IMMEDIATE` policy hook staging), `migrate.py` (`restore_epoch` carry-over to `v14`), `restore.py`.
  - `application/`: `skill_review.py` (`SkillReviewService` + `run_automatic_review_scan`), `_skill_review_preflight.py`, `_skill_review_lifecycle.py`, `_skill_review_mcp.py`, `dispatch.py` (`PreparedEffect.finalize`), `jobs.py` (`JobService.enqueue(..., job_id=...)`), `handoff_service.py`, `_handoff_render.py`.
  - `composition/`: `_daemon_handoff_factory.py`, `_daemon_session.py`, `_daemon_session_work.py`, `_daemon_restore.py`, `daemon_entry.py`.

---

## 2. Stage-1 Review `#308` 3-Part Fix Notes (`#1`–`#7`)

### Finding `#1` [Critical] — Pre-Commit Quota Reservation, W1 Slot Preservation, MCP Idempotency Safety & Retry `ProviderInvocation` Ordering

1. **Invariant:** A durable quota reservation in the accounting store must succeed before any execution job is committed to the main store, and a quota refusal or aborted admission race must never consume a task's review window slot, leave an unreserved job/provider-invocation row, or persist a cached success/cancelled idempotency outcome.
2. **Sibling sweep:** Checked all review admission and invocation-reservation entrypoints: `SkillReviewService._admit_review`, `SkillReviewService.trigger_post_session_review`, `SkillReviewService.admit_manual_review` (`src/superbrain/application/skill_review.py`), `prepare_mcp_request_improvement` & `render_request_improvement` (`src/superbrain/application/_skill_review_mcp.py`), `KernelDispatcher.dispatch` & `PreparedEffect.finalize` (`src/superbrain/application/dispatch.py`), `JobService.enqueue` (`src/superbrain/application/jobs.py`), `reserve_provider_invocation_and_quota` & `record_late_invocation_usage` (`src/superbrain/application/_skill_review_lifecycle.py`), plus all non-review `PreparedEffect` producers (`_handoff_prepare.py`, `_daemon_deep_health.py`, test domains — all safely default `finalize=None`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Pre-allocates `pre_job_id`, reserves `(pre_job_id, 1)` in `policy.db` before `brain.db` commit, and releases unused `inv_id` on pre-commit abort/race/replay via `PreparedEffect.finalize` or `_admit_review` `except`; a crash after `policy.db` commit moves older-epoch `reserved -> outcome_unknown(counted=1)` on startup reconcile. |
| 2. Restore, rollback and migration rewind state | `holds` | Pre-commit `policy.db` reservation survives store restore; uncommitted `pre_job_id` stays fail-closed counted (`outcome_unknown`) across epoch-bumped crash recovery. |
| 3. Old binaries, old data, version fences | `holds` | `JobService.enqueue(..., job_id=...)` emits standard `job.queued` schema v1 records and executes only after `v14`/`v11` runtime admission. |
| 4. Every path to the same invariant | `fixed here` | Unified pre-commit quota reservation across both `_admit_review` (auto + direct manual) and `prepare_mcp_request_improvement`, removed post-commit reserve/cancel from `render_request_improvement`, harmonized manual active-W1 reuse in `_apply` with `_preflight_review`, and ordered `policy.reserve_skill_review_invocation` before `job_svc.reserve_invocation` on worker attempts `>= 1`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | `PreparedEffect.finalize(committed_fresh)` releases raced pre-reserved quota when `was_raced_replay=True`, deadline expires before commit, or `_apply` reuses an existing active W1 slot after `REVISION_CONFLICT`. |
| 6. Authority, identity and scope | `holds` | ACL/scope authorization runs in `preflight_review` before quota reservation; retry `attempt >= 2` reuses admitted `utc_day` only after validating `(owner_id, repo_id, task_id)` and `writer_epoch`. |
| 7. Fail closed at limits and on the unknown | `holds` | Quota exhaustion or DR lock refuses admission (`CAPABILITY_UNAVAILABLE` on MCP, `skill_review_pending` on `_admit_review`) before creating Jobs, slots, idempotency rows, or `ProviderInvocation` rows. |
| 8. What actually left, and to whom | `not applicable` | Reason: pre-commit quota reservation and `ProviderInvocation` ordering govern local admission/ledger durability prior to outbound prompt assembly or process spawn. |
| 9. The world outside the daemon | `not applicable` | Reason: touches only local `policy.db` and `brain.db` stores under owner `WriterLease`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f1_quota_refusal_never_commits_job_or_burns_w1_or_corrupts_mcp_replay` + isolated mutant `MF1_dispatch_finalize_skip` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches locked §19 #4 in `2026-12-07-sp4-decisions-locked.md` (pre-send reservation without consuming W1 on pre-admission quota rejection). |

---

### Finding `#2` [Critical] — Monotonic Policy Accounting, `(job_id, attempt)` Scope/Epoch Validation & Collision-Safe Policy Restore

1. **Invariant:** Daily review accounting must be monotonically non-decreasing once spawned, concrete-cost settled, or `outcome_unknown`, must reject mismatched scope or stale writer epoch on `(job_id, attempt)` reuse, and must carry forward every live invocation atomically across restore without losing rows on `(job_id, attempt)` collisions.
2. **Sibling sweep:** Checked `reserve_skill_review_invocation`, `settle_skill_review_invocation`, `read_skill_review_invocation`, `recover_stale_skill_review_invocations` (`src/superbrain/storage/_policy_skill_review.py`), `SkillReviewPolicyRestoreStageHook.on_stage_policy` & `_merge_live_invocation_row` (`src/superbrain/storage/_policy_skill_review_restore.py`), `stage_policy_restore_effects` (`src/superbrain/storage/_policy_restore.py`), sibling hooks `SessionPolicyRestoreStageHook` (`_policy_sessions.py`) & `SkillPolicyRestoreStageHook` (`_policy_skills.py`) (both safe inside moved `BEGIN IMMEDIATE`), and `_policy_accounting.py` (`reserve_accounting_invocation`, already validates full scope tuple).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Moved all `PolicyRestoreStageHook.on_stage_policy` hooks inside `stage_policy_restore_effects`'s atomic `BEGIN IMMEDIATE ... COMMIT` in `_policy_restore.py`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Captured `staged_reserved_scopes` prior to `'reserved' -> 'outcome_unknown'` transition so both-reserved collisions lock; merged `(job_id, attempt)` collisions monotonically in-place so `UNIQUE(job_id, attempt)` never drops subsequent live rows; separated `live_db` read exceptions from `staged_policy_db` writes; passed `max(1, trust_generation)` instead of `restore_epoch=0`. |
| 3. Old binaries, old data, version fences | `holds` | Non-v11 policy tables cleanly skip review-table merge; v11 PK/UNIQUE constraints remain satisfied on every carried-forward row. |
| 4. Every path to the same invariant | `fixed here` | Enforced monotonic `counted=True` in `settle_skill_review_invocation` whenever `eff_spawned`, `eff_unknown`, prior `state != 'reserved' and prev.counted`, or concrete `eff_cost != 'unknown'`, plus `(owner_id, repo_id, task_id, utc_day)` and `writer_epoch` checks in `reserve_skill_review_invocation`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Policy reserve/settle run inside `self._immediate()` transactions; restore carry-forward executes inside staged `BEGIN IMMEDIATE` under maintenance lease. |
| 6. Authority, identity and scope | `fixed here` | `(job_id, attempt)` reuse rejects mismatched scope with `IDEMPOTENCY_CONFLICT`, rejects stale `writer_epoch < rec.writer_epoch` with `REVISION_CONFLICT`, and refuses if DR-locked (`CAPABILITY_UNAVAILABLE`). |
| 7. Fail closed at limits and on the unknown | `holds` | Missing or corrupt live `policy.db` locks all staged scopes; `'reserved'` in either live or staged moves to `'outcome_unknown' (counted=1)` and locks affected scopes. |
| 8. What actually left, and to whom | `not applicable` | Reason: policy accounting stores only IDs, scopes, UTC days, counts, and decimal/`unknown` costs without prompt or capture bytes. |
| 9. The world outside the daemon | `holds` | `open_readonly` failure on missing/corrupt external live `policy.db` triggers fail-closed DR locking without swallowing write errors. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f2_policy_accounting_monotonic_and_restore_collision_carry_forward` (paid `outcome_unknown` remains `counted=True`, scope/epoch mismatch rejected, colliding `(job_id, attempt)` + live extra row + both-reserved lock + second restore preserved) + isolated mutants `MF2a`, `MF2b`, `MF2c` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with `2026-12-07-sp4-decisions-locked.md` §19 #4 & §3.2. |

---

### Finding `#3` [Important] — Auto-Scan W2 Eligibility After `discarded` & Starvation-Free Keyset Pagination

1. **Invariant:** The automatic daemon review scan must consider every eligible task in both W1 and post-`discarded` W2 states without starving behind older ineligible or already-parked tasks.
2. **Sibling sweep:** Checked `list_pending_auto_review_tasks` (`src/superbrain/storage/_skill_review_store.py`), `SkillReviewStoreAdapter.list_pending_auto_review_tasks` (`src/superbrain/storage/skill_review.py`), `run_automatic_review_scan` (`src/superbrain/application/_skill_review_mcp.py`), and sibling `list_checkout_review_candidates` (`_skill_review_store.py`, already scans `skill_review_pending` + `updated_at DESC` without dropping `discarded`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: candidate discovery is a read-only SQL query and stateless per-tick cursor; admitted job/pending durability rests in `_admit_review`. |
| 2. Restore, rollback and migration rewind state | `holds` | Restored slots/markers preserve `m.task_id IS NULL` & `(sr.last_terminal_outcome = 'discarded' AND sr.last_window_no < 2)` continuity after restore. |
| 3. Old binaries, old data, version fences | `holds` | `run_automatic_review_scan` checks `schema_version >= 14/11` and SQL checks table presence before using `skill_review_*` or JSON1 `json_each`. |
| 4. Every path to the same invariant | `fixed here` | Updated `list_pending_auto_review_tasks` SQL to allow post-`discarded` W2 tasks with unreviewed `capture_exposure` refs and filter tasks lacking eligible `sent_to_recipient` exposures, plus keyset `(t.updated_at, t.task_id)` pagination in `run_automatic_review_scan` until `admitted >= 16` or exhausted. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Bounds each daemon scan tick at `16` admitted review jobs (64-row keyset pages) so ticks stay responsive even with large queues of blocked tasks ahead. |
| 6. Authority, identity and scope | `fixed here` | `run_automatic_review_scan` verifies `principal.owner_id == owner_id` and `policy.allows(..., Scope(repo_id, chk_id), action="request_improvement")` per task before admission. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes tasks lacking `sent_to_recipient` + `completed_model_call_id IS NOT NULL`, active jobs, terminal non-`discarded` slots, or W2 tasks with zero delta refs. |
| 8. What actually left, and to whom | `holds` | SQL `EXISTS` pre-filter guarantees only `sent_to_recipient` + verified-model-call exposures trigger scanning into recipient verification. |
| 9. The world outside the daemon | `not applicable` | Reason: reads committed store/policy snapshots on owner daemon tick only. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f3_auto_scan_w2_after_discard_and_no_starvation_past_16_tasks` + isolated mutant `MF3_auto_scan_w2_discarded_skip` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches locked §19 #2 W2 eligibility in `2026-12-07-sp4-decisions-locked.md`. |

---

### Finding `#4` [Important] — Fenced Terminal Window Transitions, Atomic In-Tx Marker Guard & `ProviderInvocation` Parity

1. **Invariant:** Terminal review window transitions must validate active lease/writer-epoch authority and check durable markers atomically inside the commit transaction, never overwriting an existing `succeeded_*` or `history_unknown` marker or leaving active `ProviderInvocation` rows unsettled.
2. **Sibling sweep:** Checked `tx_finish_review_window` & `reconcile_dead_review_windows` (`src/superbrain/storage/_skill_review_tx.py`), `finish_review_window_and_settle` (`src/superbrain/application/_skill_review_lifecycle.py`), all 5 `SkillReviewService.finish_*` methods (`src/superbrain/application/skill_review.py`), `SkillReviewStoreAdapter.tx_finish_review_window` / `read_open_provider_invocation_ids` (`src/superbrain/storage/skill_review.py`, `_skill_review_store.py`), and `SkillReviewRestoreStageHook` (`_skill_review_restore.py`, already cancels snapshot active jobs for marked tasks).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Job terminal ledger entry, window status, slot release, and marker write commit atomically inside `tx_finish_review_window`; open `ProviderInvocation` and policy rows recover/settle idempotently on restart. |
| 2. Restore, rollback and migration rewind state | `fixed here` | In-tx `skill_review_markers` guard refuses to overwrite `history_unknown`/`succeeded_*` markers (cancelling `marker_superseded` instead), and `expected_writer_epoch < restore_ep` raises `REVISION_CONFLICT`. |
| 3. Old binaries, old data, version fences | `holds` | Optional `expected_writer_epoch` and `expected_lease` parameters on `tx_finish_review_window` preserve call compatibility while `SkillReviewService` always supplies `writer_epoch`. |
| 4. Every path to the same invariant | `fixed here` | All 5 `SkillReviewService.finish_*` paths route through `_finish_common` -> `finish_review_window_and_settle` -> `tx_finish_review_window` with writer-epoch/lease fencing, atomic in-tx marker check, and `_settle_open_provider_invocations` parity. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Stale `expected_lease` (`attempt`, `writer_epoch`, `lease_id`) or `jrow.writer_epoch != expected_writer_epoch` rejects with `REVISION_CONFLICT`; concurrent marker creation inside `tx` safely suppresses overwrite. |
| 6. Authority, identity and scope | `fixed here` | Caller `JobLease` and `writer_epoch` are verified directly against `p_jobs_state` and `restore_epoch` before mutating window/marker state. |
| 7. Fail closed at limits and on the unknown | `holds` | `_settle_open_provider_invocations` settles open `ProviderInvocation` with `complete=False` (`outcome_unknown`) when `spawned=True` and `cost_usd == 'unknown'`, never fabricating `"0.00"` complete spend. |
| 8. What actually left, and to whom | `not applicable` | Reason: terminal recording and settlement occur after execution completes and write no outbound prompt data. |
| 9. The world outside the daemon | `not applicable` | Reason: bounded to SQLite transactions and CAS result descriptor blobs. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f4_finish_window_lease_epoch_fence_and_in_tx_marker_guard` + isolated mutant `MF4_tx_finish_marker_overwrite` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Consistent with §19 #3 and §3.1 durable marker rules in `2026-12-07-sp4-decisions-locked.md`. |

---

### Finding `#5` [Important] — Principal Ownership, Credential Revocation & Scope ACL Enforcement Across All Entrypoints

1. **Invariant:** Every review admission entrypoint (MCP, direct service API, and automatic daemon scan) must verify principal ownership (`principal.owner_id == owner_id`), non-revoked credential status, and policy authorization for `(repo_id, checkout_id)` before evaluating slots, markers, or quota.
2. **Sibling sweep:** Checked `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`), `prepare_mcp_request_improvement`, `render_request_improvement`, & `run_automatic_review_scan` (`src/superbrain/application/_skill_review_mcp.py`), `admit_manual_review` & `trigger_post_session_review` (`src/superbrain/application/skill_review.py`), and `policy_allows` (`src/superbrain/storage/_policy_authority.py`, validates stored principal identity, active unrevoked credential, `repo_policy.owner_id`, `repo_grant`, and `workspace_checkout`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: ACL verification is a read-only gate evaluated before any durable store or policy mutation. |
| 2. Restore, rollback and migration rewind state | `holds` | `policy.allows` reads authoritative `policy.db` (protected by policy restore fences and carry-forward). |
| 3. Old binaries, old data, version fences | `holds` | Enforced over standard `policy.db` v2+ principal/credential/grant tables. |
| 4. Every path to the same invariant | `fixed here` | Enforced `principal.owner_id == owner_id` + `svc._policy.allows(principal, Scope(repo_id, checkout_id), action="request_improvement")` at the entry of `preflight_review` (covering `admit_manual_review`, `trigger_post_session_review`, and MCP `prepare_mcp_request_improvement`) plus owner/`allows` gating in `run_automatic_review_scan`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `run_automatic_review_scan` isolates per-candidate revocation races by catching `BrainError(NOT_FOUND)` cleanly so remaining valid tasks still scan. |
| 6. Authority, identity and scope | `fixed here` | Foreign `owner_id`, missing `repo_grant`, mismatched checkout, or revoked credential all reject with `NOT_FOUND` (0 Jobs, 0 slots). |
| 7. Fail closed at limits and on the unknown | `holds` | Missing/revoked principal or grant causes `policy.allows` to return `False` -> fail closed with `NOT_FOUND`. |
| 8. What actually left, and to whom | `holds` | ACL failures emit only static `"not found"` errors without disclosing marker/slot presence. |
| 9. The world outside the daemon | `not applicable` | Reason: evaluates only local signed/admitted `policy.db` records. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f5_acl_revoked_and_cross_owner_refused_on_all_entrypoints` + isolated mutant `MF5_acl_cross_owner_bypass` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with §3.3 ACL and scope isolation rules in `2026-12-07-sp4-decisions-locked.md`. |

---

### Finding `#6` [Important] — Store `v13 -> v14` Migration `born_restore_epoch` Preserved from `restore_epoch.json`

1. **Invariant:** Migrating an existing store to `v14` must seed `skill_review_task_epochs.born_restore_epoch` from the store's persisted `restore_epoch.json` rather than a non-existent SQLite `meta` key.
2. **Sibling sweep:** Checked `apply_store_v14` & `record_task_born_epoch_in_tx` (`src/superbrain/storage/_skill_review_schema.py`), `migrate_staged_file` & `migrate_database` (`src/superbrain/storage/migrate.py`), `restore_store` (`src/superbrain/storage/restore.py`), and `_handoff_apply.py` (`record_task_born_epoch_in_tx`, confirmed to use live `read_restore_epoch(store.root, ...)` on task creation).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `migrate_staged_file` updates `skill_review_task_epochs` atomically inside staged `BEGIN IMMEDIATE ... COMMIT` prior to `PRAGMA integrity_check`, `flush_file`, and `stage_and_swap`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Tasks existing in a restored `v13` store (`restore_epoch=2`) receive `born_restore_epoch=2` on upgrade to `v14`, so carrying forward older `max_live_loss_epoch=1` never misclassifies them as `history_unknown`. |
| 3. Old binaries, old data, version fences | `fixed here` | Removed bogus `SELECT ... FROM meta WHERE key = 'restore_epoch'` from `apply_store_v14`; `migrate_database` supplies `existing_epoch` from `read_restore_epoch` to `migrate_staged_file(..., restore_epoch=existing_epoch)`. |
| 4. Every path to the same invariant | `holds` | Fresh stores (`0`), live migrated stores (`existing_epoch`), new runtime tasks (`record_task_born_epoch_in_tx`), and restore carry-forward (`SkillReviewRestoreStageHook`) all ground birth epochs in `restore_epoch.json`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Offline migration requires held exclusive `WriterLease` with closed handles (`STORE_BUSY` otherwise). |
| 6. Authority, identity and scope | `not applicable` | Reason: task birth epochs track internal data-root lineage rather than principal authorization. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing/corrupt `restore_epoch.json` on `v >= 5` refuses migration (`INTEGRITY_FAILURE`); pre-v14 backup restore lacking `live_epochs` defaults unknown backup task epochs to `0` (`< new_max_loss`). |
| 8. What actually left, and to whom | `not applicable` | Reason: updates only local integer epoch metadata during database migration. |
| 9. The world outside the daemon | `holds` | `read_restore_epoch` checks `restore_epoch.json` for symlinks/reparse points before reading `existing_epoch`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f6_v13_to_v14_migration_preserves_restore_epoch` + isolated mutant `MF6_v13_v14_restore_epoch_skip` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `2026-12-07-sp4-decisions-locked.md` §3.1 (`born_restore_epoch` & `max_live_loss_epoch`). |

---

### Finding `#7` [Minor] — Multi-Segment Exposure Deduplication & `filtered handoff` Doc Scope Alignment

1. **Invariant:** Exposure selection must check whether an event was exposed to the target recipient profile across any qualifying segment (not only the highest-index segment), and locked specification docs must accurately match whether filtered `handoff` collection occurs in Phase 1 (`SP4-1`) or Phase 2 (`SP4-2`).
2. **Sibling sweep:** Checked `list_eligible_exposed_events` (`src/superbrain/storage/_skill_review_store.py`), `SkillReviewStoreAdapter.list_eligible_exposed_events` (`src/superbrain/storage/skill_review.py`), `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`), `query_prepare_task_seam` (`src/superbrain/application/_skill_review_mcp.py`), `verify_matching_recipient` (`_skill_review_preflight.py`), and `docs/notes/2026-12-07-sp4-decisions-locked.md` Decision #2 & §3.3.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only SQL/projection query over committed exposures and segments. |
| 2. Restore, rollback and migration rewind state | `holds` | Exposure records and segment `RecipientProfile` rows are immutable once recorded and survive restore/backup intact. |
| 3. Old binaries, old data, version fences | `holds` | Optional `target_profile: RecipientProfile | None = None` keeps default highest-index fallback when `target_profile` is absent. |
| 4. Every path to the same invariant | `fixed here` | Both `preflight_review` (all admission paths) and `query_prepare_task_seam` (`prepare_task`) pass `svc._current_fingerprint.recipient_profile` to `list_eligible_exposed_events`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Snapshot read evaluates consistent join rows ordered by `canonical_event_order_key`. |
| 6. Authority, identity and scope | `holds` | If no segment for an event matched `target_profile`, the non-matching segment is still returned so `verify_matching_recipient` refuses `no_valid_recipient`. |
| 7. Fail closed at limits and on the unknown | `holds` | Incomplete profiles (`"unknown"`), non-`sent_to_recipient` exposures, and null `completed_model_call_id` are excluded; events never sent to `target_profile` stay blocked. |
| 8. What actually left, and to whom | `fixed here` | Events actually sent to the verified target recipient segment are admitted cleanly even after re-exposure on another segment, while non-matching exposures still block. |
| 9. The world outside the daemon | `not applicable` | Reason: correlates internal committed exposure metadata against pinned `RecipientProfile` keys. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f7_multi_segment_exposure_selects_target_profile` + isolated mutant `MF7_multiseg_target_profile_skip` killed (`rc=1`). |
| 11. The document agrees with itself | `fixed here` | Updated `docs/notes/2026-12-07-sp4-decisions-locked.md` Decision #2 clarifying `SP4-1` (`session_task_events`/`capture_exposure`) vs `SP4-2` (filtered `handoff` assembly). |

---

## 3. Stage-2 Codex Review `#316` 3-Part Fix Notes (`#1`–`#10`)

### Stage-2 `#1` [Critical] — Current-UTC-Bucket, Enabled-Quota & Live-Reservation Validation at Worker Invocation

1. **Invariant:** Every executable attempt must hold a live, counted (`state='reserved', counted=1`) reservation in the current applicable UTC quota bucket with quota enabled and unlocked before creating any `ProviderInvocation`.
2. **Sibling sweep:** Checked `reserve_provider_invocation_and_quota` & `reserve_quota_for_window` & `release_unused_quota_reservation` (`src/superbrain/application/_skill_review_lifecycle.py`), `reserve_skill_review_invocation` & `settle_skill_review_invocation` (`src/superbrain/storage/_policy_skill_review.py`), `SkillReviewService._admit_review` (`src/superbrain/application/skill_review.py`), and `prepare_mcp_request_improvement` (`src/superbrain/application/_skill_review_mcp.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Atomic `reserve_skill_review_invocation` (`with self._immediate()`) updates `utc_day` / `writer_epoch` only when moving an unspawned `reserved` pre-enqueue hold into the active UTC day, and `created_new_inv` releases if `job_svc.reserve_invocation` raises. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Restored `outcome_unknown` rows (`state != 'reserved'`) are rejected (`CAPABILITY_UNAVAILABLE`) on same-attempt reuse so restored unknowns cannot authorize spawning. |
| 3. Old binaries, old data, version fences | `holds` | Enforced over `policy.db` v11 `skill_review_invocations` without schema changes. |
| 4. Every path to the same invariant | `fixed here` | `reserve_provider_invocation_and_quota` now requires a valid `skill_review_windows` row (`NOT_FOUND` if missing) and passes `utc_day_for(now)`, while `reserve_skill_review_invocation` checks `rec.state == 'reserved' and rec.counted`, `status.enabled`, `not status.locked`, `used_today <= max_reviews_per_day`, and unspawned midnight-rollover capacity. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | UTC midnight rollover (`rec.utc_day != day`) atomically checks both old-day lock and new-day `enabled`/`remaining > 0`, failing closed before `job_svc.reserve_invocation` when Day 2 is at cap, disabled, or locked. |
| 6. Authority, identity and scope | `holds` | Retains `(owner_id, repo_id, task_id)` (`IDEMPOTENCY_CONFLICT`) and monotonic `writer_epoch` (`REVISION_CONFLICT`) checks prior to status/rollover checks. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Same-attempt retries after `release_unused_quota_reservation`, post-enqueue disabled configs (`enabled=False`), lowered caps (`used_today > max_reviews_per_day`), or missing window rows all fail closed (`CAPABILITY_UNAVAILABLE`/`NOT_FOUND`). |
| 8. What actually left, and to whom | `holds` | Prevents any harness invocation or `ProviderInvocation` creation once quota/bucket authorization fails. |
| 9. The world outside the daemon | `not applicable` | Reason: evaluates only local committed `policy.db` quota rows and `UTC` wall clock before process launch. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f1_midnight_rollover_released_disabled_and_outcome_unknown_reserve`; mutants `MC2_1a_midnight_reuse_old_day` and `MC2_1b_reserve_allow_released` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches locked §19 #4 (pre-send reservation, UTC-day scope, fail-closed `0` when disabled/exhausted) in `2026-12-07-sp4-decisions-locked.md`. |

---

### Stage-2 `#2` [Important] — Store Restore Live-Task Verification (§8.10:905) & `succeeded_*` > `history_unknown` Precedence (§8.10:903)

1. **Invariant:** Store restore must prefer `succeeded_*` markers over `history_unknown` regardless of which store held which, and must mark `history_unknown` whenever an unmarked snapshot task's `(task_id, binding)` cannot be verified in a readable live store.
2. **Sibling sweep:** Checked `SkillReviewRestoreStageHook.on_stage_store`, `_read_live_review_state`, `_collect_task_bindings`, and `_cancel_pending_jobs_for_marked_tasks` (`src/superbrain/storage/_skill_review_restore.py`), plus `SkillReviewStoreAdapter.verify_marker_intact` (`_skill_review_store.py`) and `restore_store` (`restore.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All marker merges, unverified `history_unknown` writes, and pending-job cancellations commit inside `restore_store`'s atomic staged SQLite transaction. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Merged markers via strict `succeeded_* > history_unknown` precedence in both directions (`live` vs `staged`), added shared `_collect_task_bindings` across both `live_db` and `staged_db`, and checked `not verified_in_live` (`live_lost or live_bindings.get(tid) != staged_binding`) on every unmarked snapshot task. |
| 3. Old binaries, old data, version fences | `holds` | `_collect_task_bindings` cleanly inspects `tasks`/`session_task_events`/`sessions` on older live `brain.db` stores lacking `v14` tables. |
| 4. Every path to the same invariant | `fixed here` | Both `live_lost=True` and healthy-live-store mismatches (missing task `T` or conflicting `(owner_id, repo_id, checkout_id, session_ref, principal_id)` binding) record `history_unknown` and cancel snapshot pending jobs. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Executes under exclusive maintenance `WriterLease` while live handles are closed. |
| 6. Authority, identity and scope | `fixed here` | Compares the full 5-tuple binding `(owner_id, repo_id, checkout_id, session_ref, principal_id)` so same-`task_id` cross-scope/session collisions cannot pass as verified. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing, unreadable, or incomplete task bindings fail closed (`history_unknown`). |
| 8. What actually left, and to whom | `not applicable` | Reason: restore hook updates internal marker/job rows without exposing capture/skill content. |
| 9. The world outside the daemon | `holds` | `open_readonly(live_db_path)` rejects symlinks/corrupt live stores into `live_lost=True` fail-closed handling. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f2_store_restore_unverified_missing_task_and_succeeded_over_history_unknown`; mutants `MC2_2a_restore_live_unknown_overwrites_succeeded` and `MC2_2b_restore_skip_live_binding_check` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:903-906` and `2026-12-07-sp4-decisions-locked.md` §3.1. |

---

### Stage-2 `#3` [Important] — Scope-Isolated Policy Restore, Live-Cost Precedence & Snapshot-Only Divergence Lock

1. **Invariant:** Policy restore must preserve committed usage in its original `(owner_id, repo_id, task_id, utc_day)` scope across collisions, prefer concrete live costs over stale snapshot costs, and lock scopes on any snapshot-only or live/snapshot accounting divergence.
2. **Sibling sweep:** Checked `_merge_live_invocation_row`, `SkillReviewPolicyRestoreStageHook.on_stage_policy`, `_lock_staged_scopes`, and `_lock_scope_in_db` (`src/superbrain/storage/_policy_skill_review_restore.py`), plus `stage_policy_restore_effects` (`_policy_restore.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All merges, collision inserts, and DR locks execute inside `_policy_restore.py`'s atomic `BEGIN IMMEDIATE ... COMMIT`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Separated exact `(job_id, attempt)` + `(owner_id, repo_id, task_id, utc_day)` in-place merges from scope/`invocation_id` collisions (preserving both rows in original scopes with unique carry-forward keys), inverted concrete cost precedence (`live` > `snapshot`), updated in-memory index maps after edits, and locked every snapshot-only row's scope. |
| 3. Old binaries, old data, version fences | `holds` | Preserves `PRIMARY KEY (invocation_id)` and `UNIQUE (job_id, attempt)` invariants while gracefully skipping pre-v11 schemas. |
| 4. Every path to the same invariant | `fixed here` | Handles UTC-day collisions, repo collisions, `invocation_id` clashes across jobs, live cost updates, and snapshot-only settled divergence uniformly inside `_merge_live_invocation_row` + post-merge sweep. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Runs inside staged `BEGIN IMMEDIATE` under maintenance `WriterLease`. |
| 6. Authority, identity and scope | `fixed here` | Prevents silent scope drift by isolating mismatched `(owner_id, repo_id, task_id, utc_day)` rows instead of overwriting staged rows in place. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Locks both live and staged colliding scopes as well as any snapshot-only settled/unknown scopes until explicit reconciliation/unlock. |
| 8. What actually left, and to whom | `not applicable` | Reason: policy restore operates exclusively on quota/cost metadata without prompts or captures. |
| 9. The world outside the daemon | `holds` | Corrupt or unreadable `live_policy_db` falls back to locking all staged scopes cleanly. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f3_policy_restore_scope_collision_live_cost_and_snapshot_only_lock`; mutants `MC2_3a_policy_restore_snapshot_cost_wins` and `MC2_3b_policy_restore_skip_snapshot_only_lock` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with §19 #4 and `2026-12-07-sp4-decisions-locked.md` §3.2. |

---

### Stage-2 `#4` [Important] — Active Lease Requirement, Per-Attempt Settlement Isolation & Explicit `review_invocation_id` Verification

1. **Invariant:** Terminalizing a `LEASED`/`RUNNING` review job requires the active attempt's matching `JobLease`, provider/policy settlement applies strictly per `(job_id, attempt)` (preserving prior `outcome_unknown` attempts), and late-usage updates must verify `review_invocation_id` ownership against the provider invocation's `(job_id, attempt)`.
2. **Sibling sweep:** Checked `tx_finish_review_window` (`src/superbrain/storage/_skill_review_tx.py`), `read_open_provider_invocation_ids` (`_skill_review_store.py`), `list_skill_review_invocation_attempts` (`_policy_skill_review.py`), `_settle_provider_and_policy_attempt` & `record_late_invocation_usage` (`_skill_review_lifecycle.py`), and all 5 `SkillReviewService.finish_*` entrypoints (`skill_review.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Corrected `UsageRecord(amount=None, complete=False)` on `OUTCOME_UNKNOWN` settlements (replacing invalid `amount="0"` discovered via `_kernel_jobs.py`) and bound target attempt inside `settlement_json`. |
| 2. Restore, rollback and migration rewind state | `holds` | Attempt-1 `outcome_unknown` records remain untouched in both `p_provider_invocations_state` and `skill_review_invocations` when Attempt 2 completes with a concrete cost. |
| 3. Old binaries, old data, version fences | `holds` | `expected_lease` remains optional strictly for pre-lease `QUEUED` transitions while mandatory for all `LEASED`/`RUNNING` transitions. |
| 4. Every path to the same invariant | `fixed here` | All 5 `finish_*` paths enforce `expected_lease` when `LEASED`/`RUNNING` and route through `_settle_provider_and_policy_attempt`; `record_late_invocation_usage` unconditionally reads `inv_rec` and validates `review_invocation_id == expected_review_id`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Same-epoch re-leases (`lease_id` / `attempt` drift) fail closed with `REVISION_CONFLICT`; stale pre-target `reserved` attempts downgrade only to `outcome_unknown`, never receiving attempt-N costs. |
| 6. Authority, identity and scope | `fixed here` | Rejects lease-less terminalization on leased/running jobs (`REVISION_CONFLICT`) and mismatched `review_invocation_id` (`IDEMPOTENCY_CONFLICT`). |
| 7. Fail closed at limits and on the unknown | `holds` | Prior `outcome_unknown` invocations stay `outcome_unknown` / `counted=1` until explicitly settled via matching `record_late_usage`. |
| 8. What actually left, and to whom | `not applicable` | Reason: internal worker completion & usage ledger settlement after run termination. |
| 9. The world outside the daemon | `not applicable` | Reason: local kernel/policy database accounting only. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f4_lease_required_per_attempt_settlement_and_late_id_check`; mutant `MC2_4_finish_allow_leaseless_running` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with SP1 §6.4 lease fencing & §19 #4 per-invocation accounting. |

---

### Stage-2 `#5` [Important] — Idempotent Post-Terminal Settlement Resume & Restart Reconciliation

1. **Invariant:** Once `tx_finish_review_window` commits terminal job/window state, both worker retries and post-crash daemon restarts must idempotently complete stranded `ProviderInvocation` and `policy.db` settlements with the persisted `(attempt, spawned, counted, cost_usd)` evidence.
2. **Sibling sweep:** Checked `tx_finish_review_window` & `_matches_terminal_retry` (`src/superbrain/storage/_skill_review_tx.py`), `skill_review_windows.settlement_json` (`_skill_review_schema.py`, `_skill_review_store.py`), `finish_review_window_and_settle` & `reconcile_pending_review_settlements` (`_skill_review_lifecycle.py`), and `reconcile_skill_review_for_runtime` (`src/superbrain/composition/_daemon_handoff_factory.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Persisted `settlement_json` atomically inside `tx_finish_review_window`; added matching-attempt idempotent resume in `_matches_terminal_retry` AND startup `reconcile_pending_review_settlements` ahead of `recover_stale_skill_review_invocations`. |
| 2. Restore, rollback and migration rewind state | `holds` | On startup after crash (even without worker retry), `reconcile_skill_review_for_runtime` drains `settlement_json` known costs before stale-epoch recovery degrades `'reserved'` to `'outcome_unknown'`. |
| 3. Old binaries, old data, version fences | `holds` | Nullable `settlement_json` on `skill_review_windows` cleanly handles windows created without it (fallback defaults). |
| 4. Every path to the same invariant | `fixed here` | Worker retry after failure before/between provider & policy settlement AND daemon restart without retry share `_settle_provider_and_policy_attempt`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Conflicting outcomes or missing/mismatched `expected_lease` on an already-terminal window still raise `REVISION_CONFLICT`; valid matching retries skip appending duplicate `job.terminal` ledger records. |
| 6. Authority, identity and scope | `holds` | Retry resume re-checks `expected_writer_epoch` and `expected_lease` before re-entering settlement. |
| 7. Fail closed at limits and on the unknown | `holds` | Preserves concrete `cost_usd` when known and `OUTCOME_UNKNOWN` (`amount=None, complete=False`) / `counted=True` when unknown. |
| 8. What actually left, and to whom | `not applicable` | Reason: post-run settlement persistence across `brain.db` and `policy.db`. |
| 9. The world outside the daemon | `not applicable` | Reason: local store/policy crash recovery without external RPC or spawn. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f5_terminal_commit_then_crash_resumes_and_reconciles_settlement`; mutant `MC2_5_finish_block_terminal_settlement_resume` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Satisfies §19 #4 ("settle EVERY actual invocation") across two-store crash windows. |

---

### Stage-2 `#6` [Important] — Release Quota Reservation on `stage_blob` Failure in Direct Admission

1. **Invariant:** Any pre-commit failure after `reserve_quota_for_window` (including CAS `stage_blob` errors) must release the unused quota reservation so failed admissions never leak daily quota.
2. **Sibling sweep:** Checked `SkillReviewService._admit_review` (`src/superbrain/application/skill_review.py`), `prepare_mcp_request_improvement` (`_skill_review_mcp.py`), and `KernelDispatcher.dispatch` (`src/superbrain/application/dispatch.py`, already stages inside `try ... finally: prepared.finalize`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Moved `self._blob_stager.stage_blob(payload_bytes)` inside `try: ... except BaseException:` in `_admit_review`, ensuring `release_unused_quota_reservation` executes if staging fails before `ks.transact`. |
| 2. Restore, rollback and migration rewind state | `holds` | Clean abort leaves zero committed Jobs/slots and `0` counted quota usage on `brain.db` and `policy.db`. |
| 3. Old binaries, old data, version fences | `holds` | Uses existing `release_unused_quota_reservation` settlement semantics (`spawned=False, counted=False`). |
| 4. Every path to the same invariant | `fixed here` | Both direct `_admit_review` and MCP `prepare_mcp_request_improvement` (`dispatch.py`) now shield `stage_blob` under quota cleanup. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Exception propagation releases the reservation synchronously in the caller thread before re-raising. |
| 6. Authority, identity and scope | `holds` | Quota scope check runs prior to reservation and error cleanup touches only the locally allocated `inv_id`. |
| 7. Fail closed at limits and on the unknown | `holds` | Staging failure re-raises `BrainError` without admitting a job while keeping remaining quota accurate. |
| 8. What actually left, and to whom | `not applicable` | Reason: local blob staging occurs prior to enqueueing or outbound prompts. |
| 9. The world outside the daemon | `holds` | Filesystem disk-full / I/O errors during CAS blob staging fail cleanly without leaking quota. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f6_stage_blob_failure_releases_direct_quota_reservation`; mutant `MC2_6_admit_stage_blob_outside_try` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Consistent with §19 #4 fail-closed pre-send reservation rules. |

---

### Stage-2 `#7` [Important] — Automatic W1 Signal Gate, Transactional W2 Slot Fence, Active-Reuse Binding Parity, Same-Window Terminal Retry & Commit-Time §8.10:899 Preconditions

1. **Invariant:** Automatic W1 requires `error_fixed`/`user_correction` material (§8.10:868), `tx_admit_review_window` requires a `discarded` W1 slot and delta for W2, exact same-window `discarded`/`cancelled` retries return the prior finished Job (§8.10:901), active-job reuse validates full binding parity (§8.10:895), and `tx_finish_review_window` re-verifies §8.10:899 preconditions before writing `SUCCEEDED` markers.
2. **Sibling sweep:** Checked `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`), `SkillReviewService._admit_review` (`skill_review.py`), `prepare_mcp_request_improvement` & `query_prepare_task_seam` (`_skill_review_mcp.py`), `tx_admit_review_window` & `tx_finish_review_window` & `tx_read_slot_for_reuse` (`_skill_review_tx.py`), and `has_agent_submitted_skill` (`_skill_review_store.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Precondition checks and `discarded(...)` coercion run atomically inside the `tx_finish_review_window` transaction alongside `job.terminal` and `skill_review_slots`. |
| 2. Restore, rollback and migration rewind state | `holds` | Failed commit-time preconditions (`session_reopened`, `agent_already_submitted_skill`, `flag_disabled`, `blocked_by_policy`) leave zero `skill_review_markers` while preserving accounting and `settlement_json` for retry resume. |
| 3. Old binaries, old data, version fences | `holds` | Optional `policy` on `tx_finish_review_window` keeps backward compatibility while `SkillReviewStoreAdapter` always supplies live `self._policy`. |
| 4. Every path to the same invariant | `fixed here` | Enforced signal check across `preflight_review` (auto W1) & `query_prepare_task_seam`, W1 predecessor fence inside `tx_admit_review_window` even when `srow is None`, same-window terminal retry across preflight & MCP, full 5-tuple binding checks across `preflight_review`, `_admit_review`, and MCP `_apply`, and commit guards inside `tx_finish_review_window`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Concurrent session reopen, agent skill submission, or flag disablement mid-execution atomically coerces `SUCCEEDED` -> `CANCELLED` / `discarded(<reason>)` inside commit tx (`§8.10:900`). |
| 6. Authority, identity and scope | `fixed here` | Validated full `(owner_id, repo_id, checkout_id, session_ref, principal_id)` binding + `active_job.kind/state` + `active_win` parity on every active-reuse branch (`manual` reuse allows grown window digest on the same task/binding strictly per `§8.10:895`). |
| 7. Fail closed at limits and on the unknown | `holds` | Unsignaled auto W1 returns `no_qualifying_signal`; missing-slot W2 raises `REVISION_CONFLICT`; commit-time precondition failures coerce to `discarded` without writing skills or markers. |
| 8. What actually left, and to whom | `holds` | Only qualifying sessions with intact flags, inactive sessions, and verified bindings persist success markers. |
| 9. The world outside the daemon | `not applicable` | Reason: enforces eligibility and state-machine invariants inside local stores. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2_f7_w1_auto_signal_w2_slot_fence_same_window_and_commit_recheck`; mutants `MC2_7a_auto_w1_skip_signal_gate`, `MC2_7b_tx_admit_w2_skip_missing_slot_check`, and `MC2_7c_tx_finish_skip_succeed_preconditions` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:868,895,899-901` and locked §19 #2–#3 in `2026-12-07-sp4-decisions-locked.md`. |

---

### Stage-2 `#8`–`#10` [Minor] — Bounded Keyset Auto-Scan (`>64` SQL Candidates), Wire Parity Diagnostics & SP4-3 O9 Daemon Note

1. **Invariant:** Daemon auto-scans must paginate past `>64` SQL-surviving blocked candidates with bounded per-tick work and stateful cross-tick cursor advance; `prepare_mcp_request_improvement` must preserve diagnostic `skill_review_result_lost` (`+ job_id`) / `skill_review_history_unknown` parity with locked wire rules; and docs must accurately reflect `profile_resolver=None` landing in `SP4-3`.
2. **Sibling sweep:** Checked `run_automatic_review_scan` (`_skill_review_mcp.py`, `skill_review.py`), `run_daemon_review_scan` (`_daemon_handoff_factory.py`), `_AdmittedOwnerSession._review_scan_cursor` (`_daemon_session.py`, `_daemon_session_work.py`), `prepare_mcp_request_improvement` (`_skill_review_mcp.py`), `docs/notes/2026-12-07-sp4-decisions-locked.md`, and `test_f3` / `test_c2_f8` / `test_c2_f9` (`tests/integration/test_sp4_review_admission.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: scan cursor is an in-memory per-daemon progress optimization over idempotent task eligibility reads, while `result_lost`/`history_unknown` errors abort before mutating store state. |
| 2. Restore, rollback and migration rewind state | `holds` | `prepare_mcp_request_improvement` surfaces `skill_review_result_lost: job_id=<id>` & `skill_review_history_unknown` faithfully from restored markers. |
| 3. Old binaries, old data, version fences | `holds` | Optional `max_scan=256` and `scan_cursor=None` defaults preserve call compatibility while `ErrorEnvelope` adheres strictly to frozen `schemas/mcp-tools-v2.json`. |
| 4. Every path to the same invariant | `fixed here` | Wired `max_scan` and `scan_cursor` through `run_automatic_review_scan`, `run_daemon_review_scan`, and `_daemon_session_work.py`; aligned `_skill_review_mcp.py` `result_lost`/`history_unknown` diagnostics; upgraded `test_f3` (`70` SQL-surviving candidates) alongside `test_c2_f8`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Bounded each daemon continuity scan tick to `max_scan=256` inspected SQL rows and `batch_cap=16` admitted jobs with wrap-around cursor reset so daemon ticks stay bounded without starving tail tasks. |
| 6. Authority, identity and scope | `holds` | `run_automatic_review_scan` checks principal/owner/scope ACL per candidate before preflight. |
| 7. Fail closed at limits and on the unknown | `holds` | `profile_resolver=None` in Phase 1 fails closed (`profile_unverified`, 0 spawns); `result_lost`/`history_unknown` never fall through to slot admission. |
| 8. What actually left, and to whom | `holds` | `make_error_envelope` keeps static allowlisted wire error strings (`"revision conflict"`, `"capability unavailable"`) so internal IDs never leak outside frozen schema boundaries while `prepare_task.degraded_codes` & internal callers receive exact markers. |
| 9. The world outside the daemon | `fixed here` | Clarified in `docs/notes/2026-12-07-sp4-decisions-locked.md` §3.3 that live host-receipt auto-discovery (`profile_resolver` default) lands in SP4-3 with `GuardedReviewRunner`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_f3`, `test_c2_f8_auto_scan_over_64_sql_candidates_bounded_cursor`, and `test_c2_f9_mcp_result_lost_and_history_unknown_diagnostics`; mutants `MC2_8_scan_skip_page_advance` and `MC2_9_mcp_result_lost_generic_message` killed (`rc=1`). |
| 11. The document agrees with itself | `fixed here` | Updated `2026-12-07-sp4-decisions-locked.md` §3.3 for MCP `result_lost`/`history_unknown` and Phase 1 `profile_resolver=None` (`SP4-3` discovery note). |

---

## 4. Stage-1 Round-3 `#322` 3-Part Fix Note (`Finding 1`)

### Round-3 `#1` [Important] — Bidirectional Restore-Merge Precedence (`live=succeeded_* > staged=history_unknown`) & Intermediate Snapshot Oracles

1. **Invariant:** Every directional restore-merge precedence branch must be guarded by a behavioral test oracle whose assertions fail if that branch is removed, and documentation/test descriptions must only claim bidirectional verification once both merge directions are exercised.
2. **Sibling sweep:** Checked all four directional marker-merge branches in `SkillReviewRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_review_restore.py:277-287`): `(a)` `srow is None` (live marker absent from intermediate snapshot, including `live=history_unknown`), `(b)` `lkind in _SUCCEEDED_MARKER_KINDS` (`live=succeeded_no_candidate` and `live=succeeded_draft` beating `staged=history_unknown`), `(c)` `str(srow[6]) in _SUCCEEDED_MARKER_KINDS` (`staged=succeeded_*` beating `live=history_unknown`), and `(d)` both `history_unknown` with real-binding preference; also swept `_cancel_pending_jobs_for_marked_tasks` (`_skill_review_restore.py:130-195`), `verify_marker_intact` (`_skill_review_store.py:151-202`), and `test_c2_f2` (`tests/integration/test_sp4_review_admission.py:2328-2620`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All merged markers (`live=succeeded_*` over `staged=history_unknown`), `srow is None` carry-forwards, and queued snapshot-job cancellations commit atomically inside `on_stage_store`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Added full reverse-direction `restore_store` tests in `test_c2_f2`: `staged=history_unknown` + queued jobs vs `live=succeeded_no_candidate` & `live=succeeded_draft` (plus `srow is None` `live=history_unknown` carry-forward across intermediate snapshots, missing task, and mismatched-session task). |
| 3. Old binaries, old data, version fences | `holds` | Reverse restore test exercises real `KERNEL_STORE_MIGRATIONS` (`v14`) and `KERNEL_POLICY_MIGRATIONS` (`v11`) restore pipelines cleanly. |
| 4. Every path to the same invariant | `fixed here` | Both `staged=succeeded_*` vs `live=history_unknown` AND `live=succeeded_no_candidate`/`succeeded_draft` vs `staged=history_unknown` plus `srow is None` carry-forward are verified against `restore_store`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Staged pending/queued review jobs (`pend_nc_job`, `pend_dr_job`) are cancelled (`status='cancelled'`, `terminal_reason='restore_superseded'`) before queue reopen (`p_jobs_state.state = 'cancelled'`). |
| 6. Authority, identity and scope | `holds` | Same-`task_id` differing session binding between healthy live and backup (`task_diff`) fails closed as `history_unknown`; surviving `live=succeeded_*` markers retain original pinned `job_id` and `result_skill_id`. |
| 7. Fail closed at limits and on the unknown | `holds` | Re-admission after reverse restore returns `admitted=False`, `reason_code='skill_review_result_lost'` with pinned `live_nc_job`/`live_dr_job` (`0` new windows queued), and `task_live_only_unk` remains `history_unknown`. |
| 8. What actually left, and to whom | `not applicable` | Reason: restore hook merges internal marker metadata and cancels pending jobs without outbound prompts or skill disclosure. |
| 9. The world outside the daemon | `holds` | Runs real `create_store_backup` + `restore_store` archive round-trips on physical filesystem directories via `maintenance_lease`. |
| 10. Evidence and oracles | `fixed here` | `test_c2_f2` passes all reverse/forward/missing/diff-binding assertions; isolated mutants `M_R3_F2_live_unknown_beats_staged_succeeded`, `M_R3_F2b_drop_srow_none_live_history_unk`, and `M_R3_F2c_drop_cancel_pending_on_restore` all killed (`rc=1`). |
| 11. The document agrees with itself | `fixed here` | `test_c2_f2` docstring, `§3 Stage-2 #2` note, and this Round-3 fix note now accurately match actual bidirectional `restore_store` test coverage. |

---

## 5. Stage-2 Codex Review `#325` 3-Part Fix Notes (`#1`–`#6` + Minors)

### Stage-2 R2 `#1` [Critical] — Atomic Rollover Preconditions & Rollback on `reserve_invocation` Failure

1. **Invariant:** A quota-day rollover must never move an invocation's `utc_day` in `policy.db` unless the invocation is proven unspawned and the paired `store.db` reservation commits atomically (or rolls back on failure).
2. **Sibling sweep:** Checked `reserve_provider_invocation_and_quota`, `reserve_quota_for_window`, and `release_unused_quota_reservation` (`src/superbrain/application/_skill_review_lifecycle.py`), `reserve_skill_review_invocation` and `rollback_skill_review_rollover` (`src/superbrain/storage/_policy_skill_review.py`), `SkillReviewPolicyPort` (`src/superbrain/ports/_skill_review_store.py`), `SkillReviewStoreAdapter.read_provider_invocations_for_job` (`src/superbrain/storage/_skill_review_store.py`), `_jobs_settlement.reserve_invocation` (`src/superbrain/application/_jobs_settlement.py`), and `SkillReviewService._admit_review` / `prepare_mcp_request_improvement`. Checked `reserve_quota_for_window` / `_finalize`: admission already releases unused holds on pre-commit abort and leaves committed holds intact when a transaction commits.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `reserve_provider_invocation_and_quota` now checks `kernel_store` (`JobState.RUNNING` + lease match) and `read_provider_invocations_for_job` before mutating `policy.db`; on any exception in `job_svc.reserve_invocation`, `rollback_skill_review_rollover` restores `(prev_utc_day, prev_writer_epoch)` iff `p_provider_invocations_state` was not committed (while preserving `D2` if `store.db` already committed `provider.reserved`). |
| 2. Restore, rollback and migration rewind state | `fixed here` | Failed `job_svc.reserve_invocation` on Day 2 (`REVISION_CONFLICT` lease or `CAPABILITY_UNAVAILABLE` accounting cap) rolls `skill_review_invocations` back cleanly to `utc_day=D1` with zero phantom Day-2 consumption; restored `outcome_unknown` rows stay rejected on rollover/rollback (`state = 'reserved' AND spawned = 0 AND cost_usd = 'unknown'`). |
| 3. Old binaries, old data, version fences | `holds` | Uses existing `policy v11` `skill_review_invocations` columns and adds `rollback_skill_review_rollover` on `SkillReviewPolicyPort` without breaking `v1..v10` upgrades. |
| 4. Every path to the same invariant | `fixed here` | Guarded both in application (`read_provider_invocations_for_job` covering all attempts `1..N`, stopping crashed spawns with `spawned=False, cost_usd='unknown'`) and in `PolicyStore.reserve_skill_review_invocation` (checking `accounting_invocations` on `attempt == 1`). |
| 5. Concurrency, shutdown and cutoffs | `holds` | `reserve_skill_review_invocation` and `rollback_skill_review_rollover` run under `with self._immediate()` (`BEGIN IMMEDIATE`), preserving Day-2 cap enforcement under concurrent workers. |
| 6. Authority, identity and scope | `holds` | Stale/non-running `JobLease` fails before any `policy.db` mutation, and `rollback_skill_review_rollover` updates only the exact unspawned `invocation_id`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Any existing `p_provider_invocations_state` row for `(job_id, attempt)` (including `RESERVED` after a crashed spawn with `spawned=False, cost_usd='unknown'`) or `accounting_invocations` row for `attempt == 1` refuses UTC rollover fail-closed (`CAPABILITY_UNAVAILABLE`). |
| 8. What actually left, and to whom | `not applicable` | Reason: reservation and rollover guard `policy.db` / `store.db` quota bookkeeping prior to provider launch without emitting prompts or capture data. |
| 9. The world outside the daemon | `holds` | Evaluated deterministically against local durable `store.db`/`policy.db` state and injected UTC `Clock`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f1_midnight_rollover_rolls_back_on_failure_and_blocks_crashed_spawn`; mutants `MC2R2_1a_rollover_no_rollback` and `MC2R2_1b_rollover_allow_existing_prov` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches §19 #4 (pre-send reservation, UTC-day accounting, fail closed on unknown/spawned ambiguity). |

---

### Stage-2 R2 `#2` [Important] — Authoritative Nullable `tasks` Binding Verification on Store Restore

1. **Invariant:** Restore `history_unknown` verification must compare authoritative `tasks` bindings without coercing `NULL` to `""` or letting `skill_review_slots`/`skill_review_windows` overwrite or fabricate `tasks` bindings.
2. **Sibling sweep:** Checked `_collect_task_bindings`, `_collect_slot_window_task_meta`, `_read_live_review_state`, and `SkillReviewRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_review_restore.py`), and swept all `is None else` expressions across `src/superbrain/storage/*restore*.py` and `src/superbrain/storage/_skill_review_*.py` (`_skill_review_tx.py`, `_skill_review_store.py`, `_skill_restore.py`, `_policy_restore.py`). All sibling restore decoders preserve `None` until NOT-NULL marker insertion after verification fails.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All `history_unknown` marker writes run inside `restore_store`'s atomic staged SQLite transaction. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `_collect_task_bindings` now reads only authoritative `tasks` rows (plus unique `session_task_events`/`sessions` fallback when `NULL`) as nullable 7-tuples `(owner_id, repo_id, checkout_id, raw_sref, raw_prin, eff_sref, eff_prin)` with zero `NULL -> ""` coercion and zero overwrite/fabrication from slots/windows. |
| 3. Old binaries, old data, version fences | `holds` | Cleanly compares nullable columns across `tasks` in both `live_db` (including older schemas missing `v14` slot/window tables) and `staged_db`. |
| 4. Every path to the same invariant | `fixed here` | Both `live_bindings` and staged `bindings` go through the same `_collect_task_bindings`, while orphan tasks present in `skill_review_slots` / `skill_review_windows` / `skill_review_task_epochs` without a `tasks` row enter `all_staged_tasks` with `staged_b = None` -> `history_unknown`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Runs exclusively inside `restore_store` under `WriterLease` maintenance fencing. |
| 6. Authority, identity and scope | `fixed here` | Prevents empty-string vs `NULL` (`'' != None`) confusion and prevents stale `skill_review_slots` / `skill_review_windows` rows from masking a diverged `tasks` session/principal binding. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Missing `tasks` rows, ambiguous multi-session `session_task_events` fallbacks, or `NULL` vs `""` mismatches fail closed to `history_unknown` (with `""` fallback serialized only into NOT-NULL marker display columns). |
| 8. What actually left, and to whom | `not applicable` | Reason: restore stage hook writes local restore markers without disclosing prompts or skill payloads. |
| 9. The world outside the daemon | `holds` | Rejects corrupt/missing live stores cleanly via `open_readonly(live_db_path)` -> `live_lost=True`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f2_restore_binding_rejects_null_to_empty_and_slot_window_overwrite`; mutant `MC2R2_2_restore_coerce_empty` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with `§8.10:903-906` strict live-store verification. |

---

### Stage-2 R2 `#3` [Important] — Policy Restore Identity Fidelity Without Synthetic Attempts/IDs

1. **Invariant:** Policy restore must preserve `(job_id, attempt)` / `invocation_id` identity with `store.db` `provider_invocations` instead of inventing unlinked synthetic attempts.
2. **Sibling sweep:** Checked `_merge_live_invocation_row`, `_lock_staged_scopes`, `SkillReviewPolicyRestoreStageHook.on_stage_policy`, `_ensure_restore_conflicts_table` (`src/superbrain/storage/_policy_skill_review_restore.py`), `apply_policy_v11`, `_query_quota_status_conn`, `list_skill_review_invocation_attempts`, and `read_skill_review_invocation` (`src/superbrain/storage/_policy_skill_review.py`), plus `_settle_provider_and_policy_attempt` / `reconcile_pending_review_settlements`.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All invocation merges, conflict inserts, and DR locks execute atomically inside `_policy_restore.py` (`BEGIN IMMEDIATE`). |
| 2. Restore, rollback and migration rewind state | `fixed here` | Eliminated `target_inv_id = new_id()` and `target_attempt += 1` from `skill_review_invocations`; clean live-only rows keep exact `(invocation_id, job_id, attempt)`, valid unspawned midnight rollovers (`D1 -> D2`) update the existing row in place while locking both days, and true key/ID collisions move to `skill_review_restore_conflicts` preserving original `orig_invocation_id, job_id, attempt` and original scope usage. |
| 3. Old binaries, old data, version fences | `fixed here` | `apply_policy_v11` creates `skill_review_restore_conflicts` (`CREATE TABLE IF NOT EXISTS`), `on_stage_policy` ensures it on restored snapshots, and `_query_quota_status_conn` checks `_table_set(db)` so pre-table DBs remain compatible. |
| 4. Every path to the same invariant | `fixed here` | `list_skill_review_invocation_attempts`, `read_skill_review_invocation`, and `_settle_provider_and_policy_attempt` see only true `(job_id, attempt)` records while `_query_quota_status_conn` sums both `skill_review_invocations` and carried-forward `skill_review_restore_conflicts`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Runs inside single-writer maintenance `WriterLease` during `restore_policy`. |
| 6. Authority, identity and scope | `fixed here` | Preserves original `(owner_id, repo_id, utc_day)` counts for both sides of a collision without conflating scopes or forging synthetic attempt numbers. |
| 7. Fail closed at limits and on the unknown | `holds` | Both snapshot and live scopes involved in any collision or divergence lock (`skill_review_accounting_locks`) until explicit unlock, and chained restores carry `skill_review_restore_conflicts` forward cleanly. |
| 8. What actually left, and to whom | `not applicable` | Reason: policy restore reconciles local quota/cost tables only. |
| 9. The world outside the daemon | `holds` | Unreadable or missing `live_policy_db` fails closed by locking all staged scopes including any staged conflict scopes. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f3_policy_restore_collision_never_invents_synthetic_attempt_or_id` and `test_c2_f3`; mutant `MC2R2_3_policy_restore_synthetic_attempt` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Satisfies §19 #4 fail-closed restore carry-forward while keeping 1:1 `ProviderInvocation` `(job_id, attempt)` identity. |

---

### Stage-2 R2 `#4` [Important] — Exact `settlement_json` & Coercion-Origin Validation in `_matches_terminal_retry`

1. **Invariant:** Terminal retry idempotency must require matching terminal state/outcome and matching settlement payload without conflating `SUCCEEDED` with `cancelled`/`discarded`.
2. **Sibling sweep:** Checked `_matches_terminal_retry` and `tx_finish_review_window` (`src/superbrain/storage/_skill_review_tx.py`), `_decode_settlement`, `finish_review_window_and_settle`, and `reconcile_pending_review_settlements` (`src/superbrain/application/_skill_review_lifecycle.py`), `SkillReviewService._finish_common` (`src/superbrain/application/skill_review.py`), and `list_terminal_windows_with_settlement` (`_skill_review_store.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `tx_finish_review_window` persists canonical requested parameters (`req_status`, `req_job_state`, `req_reason`, `req_result`, plus `attempt`, `spawned`, `counted`, `cost_usd`) into `settlement_json` atomically with `job.terminal`, so crash retries verify the exact original call and `reconcile_pending_review_settlements` continues reading `_decode_settlement` fields seamlessly. |
| 2. Restore, rollback and migration rewind state | `holds` | Preserved windows keep `settlement_json` intact across snapshot/restore (`v14` schema). |
| 3. Old binaries, old data, version fences | `fixed here` | Adding canonical `req_*` keys inside JSON keeps `_decode_settlement` backwards-compatible for existing readers (`attempt`, `spawned`, `counted`, `cost_usd`). |
| 4. Every path to the same invariant | `fixed here` | Enforces `win.settlement_json == settlement_payload` unconditionally before any normal or coerced branch returns `True` (covering `finish_discarded`, `finish_parse_error`, `finish_no_candidate`, `finish_candidate`, and `cancel`). |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Rejects conflicting concurrent/replayed finish calls (`cost_usd` drift, `counted` drift, or `SUCCEEDED` replayed on an independently `discarded`/`cancelled` window) with `REVISION_CONFLICT`. |
| 6. Authority, identity and scope | `fixed here` | Restricts `JobState.SUCCEEDED -> CANCELLED` retry matching strictly to exact in-TX coercion outcomes (`marker_superseded` or `_COERCED_DISCARD_REASONS`) AND identical original `req_result`/`req_status` in `settlement_json`. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing or mismatched `settlement_json` fails closed (`False -> REVISION_CONFLICT`). |
| 8. What actually left, and to whom | `not applicable` | Reason: terminal state machine fence operates strictly on local kernel/window ledger rows. |
| 9. The world outside the daemon | `not applicable` | Reason: pure SQLite transaction idempotency check over local `skill_review_windows` rows. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f4_terminal_retry_checks_settlement_json_and_rejects_succeeded_on_cancelled` (while existing `test_f4` coerced-retry tests continue passing); mutant `MC2R2_4_terminal_retry_skip_settlement_check` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:899-900` terminal completion vs precondition-discarded semantics. |

---

### Stage-2 R2 `#5` [Important] — Monotonic Concrete Late-Usage Cost Preservation Across Retries & Reconcile

1. **Invariant:** Settling a terminal review window on retry must never regress `policy.db` `cost_usd` below already-recorded late usage in `provider_invocations`.
2. **Sibling sweep:** Checked `_settle_provider_and_policy_attempt`, `_read_settled_provider_cost`, `record_late_invocation_usage`, `finish_review_window_and_settle`, and `reconcile_pending_review_settlements` (`src/superbrain/application/_skill_review_lifecycle.py`), `settle_skill_review_invocation` (`src/superbrain/storage/_policy_skill_review.py`), and `read_provider_invocations_for_job` (`_skill_review_store.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | If `record_late_invocation_usage` settles `p_provider_invocations_state` (`0.42`) in `store.db` and crashes before settling `policy.db`, `_settle_provider_and_policy_attempt` & `reconcile_pending_review_settlements` now inspect `p_provider_invocations_state` (`SETTLED` + CAS usage blob via `_read_settled_provider_cost`) and sync `0.42` into `policy.db`. |
| 2. Restore, rollback and migration rewind state | `holds` | Restored concrete costs stay immutable against post-restore replay/reconcile passes. |
| 3. Old binaries, old data, version fences | `holds` | Reads existing `provider-usage-v1` CAS descriptors via `tx.read_held_blob` with `p_provider_invocations_state.usage_digest`. |
| 4. Every path to the same invariant | `fixed here` | Both `_settle_provider_and_policy_attempt` (authoritative CAS settled cost > stale `settlement_json` cost) AND `PolicyStore.settle_skill_review_invocation` (`already_settled_concrete` guard preserving `prev.cost_usd` and `state == 'settled'`) independently enforce monotonicity. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `settle_skill_review_invocation` checks `prev.state` and `prev.cost_usd` atomically inside `with self._immediate()`. |
| 6. Authority, identity and scope | `holds` | Reads CAS `usage_digest` strictly scoped under `holder_id=prov_inv_id` for `(job_id, target_attempt)`. |
| 7. Fail closed at limits and on the unknown | `holds` | Never regresses `settled` -> `outcome_unknown` or lowers `counted` once concrete usage or spawn occurred. |
| 8. What actually left, and to whom | `not applicable` | Reason: local usage accounting settlement between `store.db` CAS and `policy.db`. |
| 9. The world outside the daemon | `holds` | Uses CAS-verified usage descriptors rather than trusting stale replay cost strings. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f5_completion_retry_does_not_regress_late_usage_policy_cost`; both layer mutants `MC2R2_5a_settle_overwrite_concrete_cost` and `MC2R2_5b_lifecycle_ignore_settled_provider_cost` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with §19 #4 (every actual invocation settled, concrete late usage preserved monotonically). |

---

### Stage-2 R2 `#6` [Important] — Unified Concurrent `REVISION_CONFLICT` Resolution Across Direct & MCP Admission

1. **Invariant:** Every admission entry point handling `REVISION_CONFLICT` must enforce the same job kind, scope, window digest, and terminal-retry checks.
2. **Sibling sweep:** Checked `SkillReviewService._admit_review` (`src/superbrain/application/skill_review.py`), `prepare_mcp_request_improvement` (`src/superbrain/application/_skill_review_mcp.py`), and `preflight_review` / `resolve_admission_revision_conflict` / `_match_active_slot_outcome` (`src/superbrain/application/_skill_review_preflight.py`), plus `tx_read_window_by_job` & `tx_read_marker` (`_skill_review_tx.py`). Checked `trigger_post_session_review`, `admit_manual_review`, `run_automatic_review_scan`, and `query_prepare_task_seam`: all auto/manual admission entrypoints now route `REVISION_CONFLICT` through the single shared `resolve_admission_revision_conflict` helper inside `tx`.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Both conflict resolvers run inside `KernelTx` (`tx_read_marker`, `tx_read_slot_for_reuse`, `tx.read_job`, `tx_read_window_by_job`), avoiding stale read-only snapshots and releasing any unused pre-admit reservation cleanly. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Concurrent arrival of a `history_unknown` or `succeeded_*` (`result_lost` / `already_succeeded`) marker during the admission race maps identically across direct service and MCP paths. |
| 3. Old binaries, old data, version fences | `holds` | Added transactional `tx_read_window_by_job` / `tx_read_marker` cleanly on `SkillReviewStorePort` without altering wire schemas. |
| 4. Every path to the same invariant | `fixed here` | Extracted `_match_active_slot_outcome` and `resolve_admission_revision_conflict` in `_skill_review_preflight.py`, eliminating divergent inline conflict handlers in `skill_review.py` and `_skill_review_mcp.py`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Concurrent window close into `discarded`/`cancelled` during admission race now returns `reused_terminal` on direct `admit_manual_review` as well as MCP `_apply`; manual reuse reuses matching active slot while mismatched auto returns `slot_busy`. |
| 6. Authority, identity and scope | `fixed here` | Enforces full 5-tuple slot & window binding, `active_job.kind == SKILL_REVIEW_JOB_KIND`, `active_job` `(owner_id, repo_id, checkout_id)` parity, and `active_win.source_window_digest == slot.active_window_digest`; any mismatch fails closed (`REVISION_CONFLICT`). |
| 7. Fail closed at limits and on the unknown | `holds` | Wrong-kind, wrong-scope, or mismatched-digest concurrent jobs re-raise `BrainError(ErrorCode.REVISION_CONFLICT)` on both direct service and MCP paths. |
| 8. What actually left, and to whom | `holds` | MCP path continues emitting allowlisted wire errors (`revision conflict` / `capability unavailable`) while returning pinned `job_id` only for verified active/terminal/succeeded reuses. |
| 9. The world outside the daemon | `not applicable` | Reason: resolves concurrent local database transactions only without external host calls. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r2_f6_direct_service_conflict_enforces_kind_scope_digest_and_reused_terminal`; mutant `MC2R2_6_direct_conflict_skip_reused_terminal` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:895,901` unified admission parity across automatic and manual triggers. |

---

### Stage-2 R2 Minors A & B (`Fixed Here`)

- **Minor A (`_skill_review_schema.py` `settlement_json`):** Added defensive `PRAGMA table_info(skill_review_windows)` -> `ALTER TABLE skill_review_windows ADD COLUMN settlement_json TEXT` migration guard in `apply_store_v14` for any pre-existing unmerged `v14` dev DBs.
- **Minor B (`_skill_review_tx.py` `_tx_check_succeed_preconditions`):** When `tasks.holder_session_ref IS NULL`, added `session_task_events` link verification requiring `(win.task_id, win.session_ref)` presence (matching `resolve_task_session_binding`) so null-holder tasks without a matching session binding fail closed with `"binding_mismatch"`.

---

## 6. Stage-2 Codex Review R3 `#333` 3-Part Fix Notes (`#1`–`#5` + Minors)

### Stage-2 R3 `#1` [Critical] — Durable Pending-Rollover Recovery Across Crash Between `policy.db` and `store.db`

1. **Invariant:** An attempt's quota day may advance only if the paired provider reservation commits, or if durable recovery can restore the previous `utc_day`.
2. **Sibling sweep:** Checked `reserve_provider_invocation_and_quota`, `_reconcile_pending_rollovers`, and `reconcile_pending_review_settlements` (`src/superbrain/application/_skill_review_lifecycle.py`), `reserve_skill_review_invocation`, `rollback_skill_review_rollover`, `confirm_skill_review_rollover`, `list_pending_rollover_invocations`, `recover_stale_skill_review_invocations`, and `settle_skill_review_invocation` (`src/superbrain/storage/_policy_skill_review.py`), `_ensure_rollover_cols` (`_policy_skill_review_schema.py`), `SkillReviewPolicyRestoreStageHook.on_stage_policy` (`_policy_skill_review_restore.py`), and `reconcile_skill_review_for_runtime` (`_daemon_handoff_factory.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `policy.reserve_skill_review_invocation` persists `pending_rollover_utc_day = COALESCE(pending_rollover_utc_day, D1)` and `pending_rollover_writer_epoch` in SQLite before `job_svc.reserve_invocation`; on crash recovery `_reconcile_pending_rollovers` restores `D1` if `p_provider_invocations_state` lacks `(job_id, attempt)` or confirms `D2` (`confirm_skill_review_rollover`) if `store.db` committed. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `SkillReviewPolicyRestoreStageHook.on_stage_policy` locks both `utc_day` and `pending_rollover_utc_day` whenever a backup captures a mid-rollover `reserved` row and clears transient pending fields upon moving snapshot holds to `outcome_unknown`. |
| 3. Old binaries, old data, version fences | `fixed here` | Added `pending_rollover_utc_day` & `pending_rollover_writer_epoch` inside `_policy_skill_review_schema.py` (`apply_policy_v11`) plus `_ensure_rollover_cols` `ALTER TABLE` guard for pre-existing unmerged `v11` dev DBs and `_inv_select_cols` fallback on read paths. |
| 4. Every path to the same invariant | `fixed here` | Covered runtime startup (`reconcile_skill_review_for_runtime -> reconcile_pending_review_settlements`), same-epoch `reserve_provider_invocation_and_quota` retries (auto-healing stale unbacked pending rollovers before reserving), and standalone `recover_stale_skill_review_invocations` (`attempt=1` without `accounting_invocations` restores `D1` before marking stale holds). |
| 5. Concurrency, shutdown and cutoffs | `holds` | `reserve`, `confirm`, `rollback`, and `recover` execute inside `with self._immediate()` transactions. |
| 6. Authority, identity and scope | `holds` | Confirm and rollback statements filter by exact `invocation_id` and `state = 'reserved' AND spawned = 0 AND cost_usd = 'unknown'`. |
| 7. Fail closed at limits and on the unknown | `holds` | Unbacked `D2` rollovers never remain charged against `D2`, while backed rollovers keep `D2` quota and transition cleanly under stale-epoch crash recovery. |
| 8. What actually left, and to whom | `not applicable` | Reason: recovery synchronizes local `policy.db` and `store.db` reservation state prior to external provider execution. |
| 9. The world outside the daemon | `holds` | Persisted rollover intent survives full OS process death (`SIGKILL`/restart) across reopened `DataRoot` runtimes. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r3_f1_crash_between_policy_rollover_and_store_reserve_restores_d1`; mutant `MC2R3_1_reconcile_skip_rollover_recovery` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Satisfies §19 #4 pre-send reservation and UTC-day isolation on crash. |

---

### Stage-2 R3 `#2` [Important] — Fail Closed on Equal Unresolved/Ambiguous Null Bindings During Store Restore

1. **Invariant:** Restore may treat a task binding as verified only when authoritative records resolve its session/principal unambiguously.
2. **Sibling sweep:** Checked `_collect_task_bindings`, `_is_resolved_binding`, and `SkillReviewRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_review_restore.py`), and `resolve_task_session_binding` (`_skill_review_store.py`). Checked `resolve_task_session_binding`: already returns `None` whenever `eff_sref` or `sessions.principal_id` cannot be resolved.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Runs inside `restore_store`'s atomic staged transaction before opening queue or runtime. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Added `_is_resolved_binding(b)` requiring both `eff_sref` and `eff_prin` (`b[5]` & `b[6]`) to be non-empty strings before `live_bindings.get(tid) == staged_b` can mark `verified_in_live=True`. |
| 3. Old binaries, old data, version fences | `holds` | Handles both legacy schemas (`tasks` without `session_task_events`) and multi-session tasks identically. |
| 4. Every path to the same invariant | `fixed here` | Rejects `0` `session_task_events` (`eff_sref is None`), `>=2` distinct `session_task_events` (`len(erows) == 1` false -> `eff_sref is None`), and missing `sessions.principal_id` (`eff_prin is None`) even when `live_db` and `staged_db` share the same ambiguity. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Executes under exclusive maintenance `WriterLease` during restore. |
| 6. Authority, identity and scope | `fixed here` | Prevents `None == None` tuple equality from verifying unattributed or multiply-attached tasks as clean. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Unresolved or ambiguous null task bindings unconditionally receive `history_unknown`. |
| 8. What actually left, and to whom | `not applicable` | Reason: restore hook tags local `skill_review_markers` without sending outbound messages. |
| 9. The world outside the daemon | `holds` | Operates on physical backup vs live SQLite snapshots via `open_readonly`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r3_f2_restore_rejects_equal_ambiguous_null_bindings`; mutant `MC2R3_2_restore_allow_unresolved_binding` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:905` fail-closed restore rule. |

---

### Stage-2 R3 `#3` [Important] — Require Durable `invocation_id` Agreement for Policy Restore In-Place Merge

1. **Invariant:** Restore may merge invocation records in place only when their durable `invocation_id` also agrees.
2. **Sibling sweep:** Checked `_merge_live_invocation_row` (both same-day merge and `valid_rollover_merge` branches) and `_upsert_conflict_row` (`src/superbrain/storage/_policy_skill_review_restore.py`), plus `_query_quota_status_conn` (`_policy_skill_review.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Runs inside `_policy_restore.py`'s atomic `BEGIN IMMEDIATE` transaction. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Added `str(key_match[0]) == inv_id` to `same_identity_entity`, covering both same-day and unspawned UTC-rollover merges so distinct `invocation_id`s never overwrite each other in place. |
| 3. Old binaries, old data, version fences | `holds` | Preserves existing `PRIMARY KEY (invocation_id)` and `UNIQUE (job_id, attempt)` schema contracts. |
| 4. Every path to the same invariant | `fixed here` | Both same-day merges and rollover merges check `same_identity_entity`, routing any `invocation_id` mismatch to `_upsert_conflict_row(..., conflict_reason="invocation_id_mismatch")`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Single-writer maintenance lease during restore. |
| 6. Authority, identity and scope | `fixed here` | Keeps snapshot `invocation_id` intact in `skill_review_invocations` and preserves distinct live `invocation_id` usage separately in `skill_review_restore_conflicts`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Locks affected `(owner_id, repo_id, utc_day)` scopes via `skill_review_accounting_locks` on any `invocation_id_mismatch`. |
| 8. What actually left, and to whom | `not applicable` | Reason: local `policy.db` merge logic without outbound egress. |
| 9. The world outside the daemon | `holds` | Executed across real backup/live SQLite files under `restore_policy`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r3_f3_policy_restore_distinct_invocation_id_records_collision`; mutant `MC2R3_3_policy_restore_ignore_inv_id_mismatch` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `Stage-2 R2 #3` identity alignment between `store.db` and `policy.db`. |

---

### Stage-2 R3 `#4` [Important] — Canonical Conflict Deduplication Across Repeated & Cross-Table Restores

1. **Invariant:** Carrying forward invocation history across repeated restores must deduplicate conflicts by canonical invocation identity/scope rather than synthetic `conflict_id` so quota is never double-counted.
2. **Sibling sweep:** Checked `_canonical_conflict_id`, `_upsert_conflict_row`, and `SkillReviewPolicyRestoreStageHook.on_stage_policy` (`src/superbrain/storage/_policy_skill_review_restore.py`), `_ensure_restore_conflicts_table` (`_policy_skill_review_schema.py`), and `_query_quota_status_conn` (`_policy_skill_review.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Upserts and cross-table dedup cleanup execute inside `_policy_restore.py`'s atomic transaction. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Replaced random `new_id()` conflict IDs with deterministic SHA-256 `_canonical_conflict_id` over `(orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day)` with monotonic `ON CONFLICT(conflict_id) DO UPDATE`, plus canonical cross-table dedup against `skill_review_invocations`. |
| 3. Old binaries, old data, version fences | `fixed here` | Re-hashing carried-forward `live_conflicts` rows through `_upsert_conflict_row` normalizes any prior UUID-keyed conflict rows onto canonical SHA-256 keys during restore. |
| 4. Every path to the same invariant | `fixed here` | Deduplicates both live-collision conflicts vs snapshot conflicts AND carried-forward conflicts vs canonical `skill_review_invocations` rows (both at `_upsert_conflict_row` entry and via post-merge cleanup). |
| 5. Concurrency, shutdown and cutoffs | `holds` | Executed under exclusive maintenance `WriterLease`. |
| 6. Authority, identity and scope | `holds` | Exact `(orig_invocation_id, job_id, attempt, owner_id, repo_id)` scoping prevents unrelated scopes from colliding while eliminating double-counts for the same logical invocation. |
| 7. Fail closed at limits and on the unknown | `holds` | Scopes remain locked in `skill_review_accounting_locks` while counts stay monotonically accurate (`used_today == 1`, never `2` or `3`). |
| 8. What actually left, and to whom | `not applicable` | Reason: local `policy.db` carry-forward deduplication without outbound payloads. |
| 9. The world outside the daemon | `holds` | Verified over repeated `create_policy_backup` + `restore_policy` filesystem round-trips. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r3_f4_repeated_restores_dedup_conflicts_without_double_counting`; mutant `MC2R3_4_policy_restore_random_conflict_id` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches §19 #4 non-inflationary quota carry-forward on policy restore. |

---

### Stage-2 R3 `#5` [Important] — Full Marker Kind/Scope/Binding/Revision & Terminal Job-State Checks in Conflict Resolver

1. **Invariant:** Admission may return a reused job ID only after verifying its job kind, scope, task binding, terminal/succeeded state consistency, and window/marker identity.
2. **Sibling sweep:** Checked `resolve_admission_revision_conflict`, `_match_terminal_slot_outcome`, `_eval_active_slot`, and `_match_active_slot_outcome` (`src/superbrain/application/_skill_review_conflicts.py`), `preflight_review` (`_skill_review_preflight.py`), `verify_marker_intact` / `verify_marker_intact_conn` (`_skill_review_store.py`), `tx_verify_marker_intact` (`_skill_review_tx.py`), and `SkillReviewService` / `prepare_mcp_request_improvement`.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Runs inside `KernelTx` (`tx_verify_marker_intact`, `tx_read_window_by_job`, `tx.read_job`) with consistent transactional snapshot state. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Corrupt, wrong-kind, or unlinked post-restore markers fall through cleanly to `result_lost` rather than false `already_succeeded`. |
| 3. Old binaries, old data, version fences | `holds` | Exposed `tx_verify_marker_intact` on `SkillReviewStorePort` / `SkillReviewStoreAdapter` sharing exact SQL logic with `verify_marker_intact`. |
| 4. Every path to the same invariant | `fixed here` | Unified `preflight_review` and `resolve_admission_revision_conflict` onto shared `verify_marker_intact_conn` (marker checks) and `_match_terminal_slot_outcome` / `_eval_active_slot` (terminal & active slot checks). |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Terminal reuse requires BOTH `last_win.status == slot.last_terminal_outcome` AND `term_job.state in TERMINAL_JOB_STATES`, rejecting active/inconsistent slot states even mid-race. |
| 6. Authority, identity and scope | `fixed here` | Enforces marker 5-tuple binding, `job.kind == 'skill_review'`, `job` `(owner_id, repo_id, checkout_id)`, `window` 5-tuple binding, `source_window_digest`, and `skill_revisions` presence before returning `already_succeeded`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Marker binding conflicts and terminal state/window mismatches fail closed (`return None -> REVISION_CONFLICT`), while lost/wrong-kind marker jobs report `result_lost`. |
| 8. What actually left, and to whom | `holds` | Never leaks non-`skill_review` or cross-scope job IDs as reused review results. |
| 9. The world outside the daemon | `not applicable` | Reason: validates committed local store metadata inside SQLite transactions. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r3_f5_conflict_resolver_checks_marker_kind_scope_and_terminal_job_state`; mutants `MC2R3_5a_conflict_resolver_skip_marker_intact` and `MC2R3_5b_conflict_resolver_skip_terminal_state` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10:895,901-903` marker & terminal retry invariants. |

---

### Stage-2 R3 Minors (`Fixed Here`)

- **Minor 1 (`_skill_review_store.py` / `_skill_review_tx.py` `settlement_matches`):** Replaced raw JSON string equality (`win.settlement_json == settlement_payload`) with decoded canonical field matching (`settlement_matches`) verifying `attempt`, `spawned`, `counted`, `cost_usd`, and requested transition metadata.
- **Minor 2 (`_skill_review_lifecycle.py` `reconcile_pending_review_settlements`):** Restricted `needs_prov` unknown-cost replay condition strictly to `st is InvocationState.OUTCOME_UNKNOWN and t_cost != "unknown"` (never re-selecting already-settled `InvocationState.SETTLED` windows).
- **Minor 3 (`_skill_review_store.py` `tx_check_succeed_preconditions`):** When `tasks.holder_session_ref IS NULL`, fails closed (`"binding_mismatch"`) if `session_task_events` table is absent as well as when `(win.task_id, win.session_ref)` link is missing.

---

## 7. Stage-2 Codex Review R4 `#336` 3-Part Fix Notes (`#1`–`#3` + Minors)

### Stage-2 R4 `#1` [Important] — Conflict Equivalence Checks `(task_id, utc_day)` & Merges Stronger Usage on Restore

1. **Invariant:** Restore deduplicates only invocation records that match across the full `(invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day)` equivalence tuple and always preserves the strongest monotonic accounting evidence (`counted`, `spawned`, `cost_usd`, `state`, `writer_epoch`, `settled_at`).
2. **Sibling sweep:** Checked `SkillReviewPolicyRestoreStageHook.on_stage_policy`, `_upsert_conflict_row`, `_replay_conflict_rows`, and `_merge_live_invocation_row` in `src/superbrain/storage/_policy_skill_review_restore.py`, plus `SkillReviewRestoreStageHook.on_stage_store` in `src/superbrain/storage/_skill_review_restore.py` and `read_skill_review_quota_status` / `settle_skill_review_invocation` in `src/superbrain/storage/_policy_skill_review.py` (all accounting queries sum `skill_review_invocations` + distinct `skill_review_restore_conflicts`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Policy restore stages inside a single staged SQLite connection before swapping live `policy.db`; any exception aborts restore cleanly without partial conflict drops. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `_upsert_conflict_row` merges stronger evidence into canonical `skill_review_invocations` only on full 7-tuple equivalence, and `_replay_conflict_rows` replays both captured `staged_conflicts` and `live_conflicts` across `live_missing`, `live_corrupt`, and normal merge branches. |
| 3. Old binaries, old data, version fences | `fixed here` | Capturing and clearing pre-existing `staged_conflicts` before replay normalizes legacy conflict IDs onto canonical SHA-256 `conflict_id`s across repeated `v11` restores. |
| 4. Every path to the same invariant | `fixed here` | Both staged-conflict replay and live-conflict replay route exclusively through `_replay_conflict_rows -> _upsert_conflict_row`, removing the unmerged post-loop deletion path. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Cross-day (`utc_day`) mismatches are retained as distinct `skill_review_restore_conflicts` and keep their UTC-day scope locked instead of colliding or disappearing. |
| 6. Authority, identity and scope | `fixed here` | Canonical match now requires identical `(orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day)`, preventing cross-task or cross-day conflation within the same `(owner_id, repo_id)`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Stronger evidence (`state='outcome_unknown'`, `spawned=1`, concrete `cost_usd`, `counted=1`) is promoted monotonically (`settled` + known cost > `outcome_unknown` > `settled` > `reserved`) and mismatched tuples retain conflict + accounting locks. |
| 8. What actually left, and to whom | `not applicable` | Reason: local `policy.db` restore conflict reconciliation without outbound provider or MCP payloads. |
| 9. The world outside the daemon | `holds` | Verified across filesystem `create_policy_backup` + `restore_policy` round-trips for both staged-stronger and cross-`task_id`/cross-`utc_day` directions. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r4_f1_restore_conflict_cleanup_checks_task_day_and_merges_stronger_usage`; mutants `MC2R4_1a_conflict_merge_ignore_task_utc_day` and `MC2R4_1b_conflict_merge_skip_evidence_upgrade` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§19 #4` monotonic `skill_review` invocation accounting across policy restore and `v11` DR carry-forward rules. |

---

### Stage-2 R4 `#2` [Important] — Marker & Slot Reuse Verify `skill_review_windows.task_id`

1. **Invariant:** A reused job's `skill_review_windows` record must belong to the requested `task_id` in addition to matching owner/repo/checkout/session/principal scope and window digest.
2. **Sibling sweep:** Checked `verify_marker_intact_conn`, `tx_verify_marker_intact`, and `read_window_by_job` in `src/superbrain/storage/_skill_review_store.py`; `_match_active_slot_outcome`, `_match_terminal_slot_outcome`, `_eval_active_slot`, and `resolve_admission_revision_conflict` in `src/superbrain/application/_skill_review_conflicts.py`; `preflight_review` in `src/superbrain/application/_skill_review_preflight.py`; and `tx_admit_review_window` / `tx_finish_review_window` in `src/superbrain/storage/_skill_review_tx.py`.
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `resolve_admission_revision_conflict` executes marker, slot, window, and job reads inside one `KernelTx` snapshot, while `preflight_review` runs read-only store/job checks before `tx_admit_review_window` re-verifies atomically in `KernelTx`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Cross-task marker/window corruption after restore fails `verify_marker_intact_conn` (`str(wrow[0]) == marker.task_id`) cleanly into `skill_review_result_lost` rather than false `already_succeeded`. |
| 3. Old binaries, old data, version fences | `holds` | Operates against `skill_review_windows.task_id` in existing `v14` schema with zero schema migration needed. |
| 4. Every path to the same invariant | `fixed here` | Enforced consistently in `verify_marker_intact_conn` (marker path), `_match_active_slot_outcome` (active-slot path), `_match_terminal_slot_outcome` (terminal-slot path), and `slot.task_id == task_id` / `marker.task_id == task_id` guards in `preflight_review` and `resolve_admission_revision_conflict`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Active and terminal slot reuse when two tasks share `(session_ref, owner_id, repo_id, checkout_id)` cannot alias onto another task's active or discarded window. |
| 6. Authority, identity and scope | `fixed here` | Elevates `task_id` equality across marker, slot, and `skill_review_windows` alongside 5-tuple binding and job scope checks. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Corrupted cross-task active/terminal slots return `None -> REVISION_CONFLICT` while cross-task succeeded markers report `skill_review_result_lost` (`job_id` preserved for diagnostics). |
| 8. What actually left, and to whom | `holds` | Prevents emitting another task's `job_id` or `result_ref` to direct service or MCP callers sharing a session. |
| 9. The world outside the daemon | `not applicable` | Reason: evaluates persisted SQLite metadata inside store transactions without external process I/O. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r4_f2_marker_and_slot_reuse_verify_window_task_id`; mutants `MC2R4_2a_marker_skip_window_task_id`, `MC2R4_2b_active_slot_skip_win_task_id`, and `MC2R4_2c_terminal_slot_skip_win_task_id` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§8.10` one-slot-per-task isolation and per-`(task_id, binding)` marker invariants. |

---

### Stage-2 R4 `#3` [Important] — Terminal Slot Reuse Enforces Expected Terminal `JobState`

1. **Invariant:** A reused terminal slot's `JobRecord.state` must match the persisted `last_terminal_outcome` and `skill_review_windows.status` (`JobState.CANCELLED` for `discarded`; `CANCELLED`/`FAILED` for `cancelled`, never `SUCCEEDED`).
2. **Sibling sweep:** Checked `_match_terminal_slot_outcome` (`src/superbrain/application/_skill_review_conflicts.py`), `matches_terminal_retry` (`src/superbrain/storage/_skill_review_store.py` — already enforced `JobState.CANCELLED`), `tx_finish_review_window` (`src/superbrain/storage/_skill_review_tx.py`), and `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Evaluates slot, window, and terminal job state atomically inside `KernelTx`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Rewound or corrupted state where a `discarded`/`cancelled` slot points to a `SUCCEEDED` job now fails closed (`REVISION_CONFLICT`) rather than surfacing `reused_terminal`. |
| 3. Old binaries, old data, version fences | `holds` | Removed unused `TERMINAL_JOB_STATES` import; relies strictly on persisted `JobState` enum values and `v14` `last_terminal_outcome` values. |
| 4. Every path to the same invariant | `fixed here` | Aligned `_match_terminal_slot_outcome` (`preflight_review` and `resolve_admission_revision_conflict`) with `tx_admit_review_window` / `matches_terminal_retry`: `expected_states = (JobState.CANCELLED,)` for `discarded` and `(JobState.CANCELLED, JobState.FAILED)` for `cancelled`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | W1->W2 retries and shutdown cancellations reuse terminal jobs only when `JobState` and window outcome agree. |
| 6. Authority, identity and scope | `holds` | Continues verifying `last_win.task_id == slot.task_id`, 5-tuple binding, `SKILL_REVIEW_JOB_KIND`, and `(owner_id, repo_id, checkout_id)`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Any `JobState.SUCCEEDED` (or `FAILED` when `discarded`) on a terminal slot fails closed (`return None -> REVISION_CONFLICT`). |
| 8. What actually left, and to whom | `holds` | Never mislabels a succeeded job as `terminal_discarded` or `terminal_cancelled` in MCP or service responses. |
| 9. The world outside the daemon | `not applicable` | Reason: inspects local job/slot/window state inside SQLite transactions without external I/O. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r4_f3_terminal_slot_rejects_succeeded_job_for_discarded_or_cancelled_slot`; mutant `MC2R4_3_terminal_slot_allow_succeeded_for_discarded` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns terminal slot reuse with `tx_finish_review_window` terminal state mapping (`discarded`/`cancelled` <-> `CANCELLED`/`FAILED`, never `SUCCEEDED`). |

---

### Stage-2 R4 Minors (`Fixed Here`)

- **Minor 1 (`_policy_skill_review.py` `settle_skill_review_invocation`):** Added `_ensure_rollover_cols(db)` inside the settlement transaction, matching `reserve_skill_review_invocation`, `rollback_skill_review_rollover`, `confirm_skill_review_rollover`, and `recover_stale_skill_review_invocations`.
- **Minor 2 (`_policy_skill_review_restore.py` `on_stage_policy`):** Captured and cleared existing `skill_review_restore_conflicts` before live merge and replayed them via `_replay_conflict_rows`, normalizing any legacy `conflict_id` onto canonical SHA-256 `conflict_id` across `live_missing`, `live_corrupt`, and live-merge restore paths.
- **Minor 3 (`tests/integration/test_sp4_review_admission.py` `test_c2r3_f1`):** Switched the post-reopen `D2` recovery step from direct `reconcile_pending_review_settlements` invocation to daemon composition startup entrypoint `reconcile_skill_review_for_runtime(rt=rt2, clock=clock)`.

---

## 8. Stage-2 Codex Review R5 `#347` 3-Part Fix Notes (`#1` + Minors)

### Stage-2 R5 `#1` [Important] — Conflict Upsert Shares Monotonic Settled Cost Precedence Over `outcome_unknown`

1. **Invariant:** When restore deduplicates equivalent invocation records, the retained `state`, `cost_usd`, `settled_at`, `counted`, `spawned`, and `writer_epoch` must come from the strongest accounting evidence (`settled` concrete cost always overrides `outcome_unknown` concrete cost and stale timestamps in both canonical and conflict-table paths).
2. **Sibling sweep:** Checked `_merge_conflict_evidence`, `_upsert_conflict_row`, `_replay_conflict_rows`, `_merge_live_invocation_row`, and `SkillReviewPolicyRestoreStageHook.on_stage_policy` in `src/superbrain/storage/_policy_skill_review_restore.py`, plus `SkillReviewPolicyMixin.read_skill_review_quota_status`, `settle_skill_review_invocation`, and `recover_stale_skill_review_invocations` in `src/superbrain/storage/_policy_skill_review.py` (all conflict writes route exclusively through `_upsert_conflict_row -> _merge_conflict_evidence`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Conflict merging and updates execute inside the staged `policy.db` restore transaction before atomic swap; partial writes cannot commit. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Extracted single `_merge_conflict_evidence` helper shared by both canonical `skill_review_invocations` updates and `skill_review_restore_conflicts` conflict merges, promoting `settled` concrete cost and `settled_at` over `outcome_unknown` in both replay orders (`staged -> live` and `live -> staged`). |
| 3. Old binaries, old data, version fences | `holds` | Operates on existing `v11` `skill_review_invocations` and `skill_review_restore_conflicts` schemas without new columns or version bumps. |
| 4. Every path to the same invariant | `fixed here` | Eliminated the divergent SQL `ON CONFLICT DO UPDATE` `CASE` branch so both canonical-table merges and conflict-table merges execute the exact same `_merge_conflict_evidence` function (`_merge_live_invocation_row` handles direct staged-vs-live precedence where concrete live cost takes priority). |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Replaying `staged_conflicts` then `live_conflicts` produces identical monotonic `(state, cost_usd, settled_at, counted, spawned)` regardless of snapshot/live order across cutoff restores. |
| 6. Authority, identity and scope | `holds` | Canonical merges still enforce full 7-tuple equivalence `(invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day)` and conflict rows normalize `conflict_id` via the same 7-tuple hash. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Concrete `settled` cost supersedes `outcome_unknown` fallback estimates, `outcome_unknown` supersedes `reserved` / `'unknown'` cost, `counted` remains `1`, and `settled_at` tracks the authoritative settled record. |
| 8. What actually left, and to whom | `not applicable` | Reason: local `policy.db` restore conflict deduplication without outbound payloads. |
| 9. The world outside the daemon | `holds` | Verified via `create_policy_backup` + `restore_policy` filesystem round-trips in `test_c2r4_f1` and `test_c2r5_f1`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_c2r5_f1_conflict_upsert_merges_settled_cost_over_outcome_unknown_both_orders` (`staged outcome_unknown` + `live settled`, reverse order, and canonical `outcome_unknown` + `live settled`); mutants `MC2R5_1a_conflict_upsert_keep_stale_unknown_cost`, `MC2R5_1b_conflict_upsert_skip_settled_at_promotion`, `MC2R5_1c_canonical_drop_task_id_only`, and `MC2R5_1d_canonical_drop_utc_day_only` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `§19 #4` monotonic `skill_review` invocation accounting across `v11` DR restore. |

---

### Stage-2 R5 Minors (`Fixed Here`)

- **Minor 1 (`tests/integration/test_sp4_review_admission.py` `test_c2r4_f1`):** Seeded a pre-backup conflict row before `create_policy_backup` and separated live mismatched conflicts into a `utc_day`-only mismatch (`task_id='t-snap', utc_day='2026-12-08'`) and a `task_id`-only mismatch (`task_id='t-other', utc_day='2026-12-07'`), catching single-predicate drops (`MC2R5_1c` & `MC2R5_1d` killed).
- **Minor 2 (`docs/notes/2026-12-07-sp4-1-admission.md` R4 `#2` Lens 1):** Corrected the Lens 1 description to reflect that `resolve_admission_revision_conflict` executes inside a single `KernelTx` snapshot while `preflight_review` runs read-only store/job checks before `tx_admit_review_window` re-verifies atomically in `KernelTx`.




