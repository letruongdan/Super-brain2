# SP4-1 Unified Skill Review Admission, Shared Store v14 / Policy v11 Foundation & Stage-1 Fix Notes (`2026-12-07`)

**Status:** Stage-1 review remediation complete (`#308` Findings `#1`–`#7` addressed).  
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
