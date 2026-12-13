# SP4 Remediation Fix Notes — Stream B (`F04`–`F10`)

- **Branch / Baseline:** `swarm-sp4-stream-b-6c26a8d9` (branched from `9a6a49f5`, merged v3 `641efd3e`, v4 `44c2f3c6`, v5 `1c97f1db`, v6 `99a237a2`)
- **Active Test Seal Manifest:** `C:/Users/letru/.gemini/antigravity/brain/c3b9a06f-88c1-428c-8aa7-b2fc16923deb/scratch/sp4-remediation-test-seal.json` (`sha256:4c29a9fb755f07c8f19be9e2a77d242dc52134740425463a2fad30e9213be11c`, `310` files; prior v5 run `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`)
- **Scope:** Review Admission, Launch Synchronization, Provenance & Commit (`F04`–`F10`), plus `#584` `query_prepare_task_seam` coordination fix for Stream A `F01`.

---

## `F04` — Synchronized Pre-Launch Barrier & Non-Blocking Daemon Worker

- **Files Changed:** `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_finish.py`, `src/superbrain/composition/_daemon_review_worker.py`

### 1. Invariant
No external review runner process may be spawned after staging I/O unless a single atomic pre-launch check of live ACL, feature flags, O9 receipt freshness, session state/fence, restore epoch, writer epoch, worker generation, and shutdown state succeeds inside the launch boundary without blocking owner-thread health or sibling handlers during subprocess execution.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_exec.py` (`prepare_review_job_op`, `_prelaunch_gate`):** Reads current clock time dynamically via `job_svc._clock.now()` so clock advances between `prepare` and launch cannot reuse expired O9 receipts; checks on-owner-thread identity (`threading.get_ident() == owner_thread_id`) before querying SQLite `Store`/`PolicyStore` (verifying live read ACLs, repo policy flags, quota/DR lock, O9 receipt TTL, session state + `session_fence`, and writer/restore epoch) and performs thread-safe receipt TTL verification on worker threads. On prelaunch failure, releases any reserved quota before returning.
- **`src/superbrain/application/_skill_review_finish.py` (`run_prepared_review_subprocess`):** Invokes `prepared.prelaunch_gate()` immediately before `svc._review_runner.run(...)` and converts non-`None` failures into a clean `ReviewRunResult(spawned=False, ...)` with zero runner spawns.
- **`src/superbrain/composition/_daemon_review_worker.py` (`DaemonReviewWorker.step`):** Captures active `epoch`, `generation`, and `stopping` state under `self._lock` before launching the runner thread; wraps `prelaunch_gate` in `_worker_gate` asserting matching generation and not stopping; updates `_running_future` / completion safely without stalling `get_health` (`<= 0.5s`) or sibling ticks.
- **`src/superbrain/application/_skill_review_preflight.py` (`preflight_review`):** Checked; preserves admission-time blocking reason priority before same-window terminal cancellation lookup so `post_session_review_enabled=False` yields `pending_fallback`.
- **`src/superbrain/composition/_daemon_handoff_factory.py`:** Checked untouched (owned by Stream A); delegates directly to `DaemonReviewWorker`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-launch gate failure releases live reservation before marking job cancelled, keeping `skill_review_invocations` consistent. |
| 2. Restore, rollback and migration rewind state | fixed here | `_prelaunch_gate` re-reads live restore epoch and writer epoch immediately prior to spawn, aborting cleanly if restored mid-staging. |
| 3. Old binaries, old data, version fences | not applicable | Barrier recheck operates purely on in-memory daemon generation/lock and existing v14/v11 SQLite schemas with no durable format changes. |
| 4. Every path to the same invariant | fixed here | Both direct `execute_review_job` (owner thread) and daemon `DaemonReviewWorker.step` (off-thread + `_worker_gate`) enforce `prelaunch_gate` immediately before `runner.run`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `DaemonReviewWorker` executes blocking `runner.run` off the owner thread while gating SQLite access to owner thread and cancelling cleanly on `_generation` / `_stopping` transitions. |
| 6. Authority, identity and scope | fixed here | Re-verifies principal ACL (`has_source_read_acl` / `request_improvement`), policy flags, writer epoch, and receipt validity at the launch boundary rather than trusting admission-time checks. |
| 7. Fail closed at limits and on the unknown | holds | Any stale receipt (`receipt_expire`), missing binding, or generation mismatch fails closed with `spawned=False` and `0` runner calls. |
| 8. What actually left, and to whom | holds | Zero prompt bytes leave the process to the runner when any barrier mutation occurs post-staging. |
| 9. The world outside the daemon | fixed here | Closes the TOCTOU window where external policy/ACL/clock/session changes occur after job enqueue or staging I/O before subprocess fork. |
| 10. Evidence and oracles | fixed here | Verified via `test_f04` (`get_health <= 0.5s` + all 6 barrier mutations `acl_revoke`, `flag_disable`, `receipt_expire`, `session_reopen`, `restore`, `shutdown`) and killed isolated mutant (`calls=1` on `acl_revoke`, `rc=1`). |
| 11. The document agrees with itself | holds | Matches `PreparedReviewExecution.prelaunch_gate` contract across `_skill_review_exec.py` and `_skill_review_finish.py`. |

---

## `F05` — Pinned W1 Snapshot & Locked W2 Terminal/Trigger Rules

- **Files Changed:** `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_mcp.py`, `src/superbrain/application/skill_review.py`

### 1. Invariant
Every admitted review window must execute solely over the immutable `(event_ref, digest)` item set pinned at admission (never pulling later valid events into W1 on first try or retry), rechecking live per-item permission before launch and opening W2 strictly after a discarded W1 with qualifying delta signal.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_lifecycle.py` (`build_review_job_spec`):** Records pinned `event_refs` (`ObjectRef` tuples of `id` + `digest`) and `session_fence` directly in the admitted job spec payload.
- **`src/superbrain/application/_skill_review_context.py` (`extract_job_admission_pins`, `filter_snapshot_to_pinned`, `prepare_review_context`):** Reads the job's CAS payload via `tx.read_held_blob(jrec.payload_digest, holder_id=jrec.job_id)`, verifies live read ACL/expiry per pinned ref (`pins_ok`), and filters `TaskProvenanceSnapshot.candidates` strictly to `(item_id, content_digest)` (and derived handoffs backed by those pinned events) so late valid events committed post-admission cannot enter W1.
- **`src/superbrain/application/_skill_review_exec.py` (`prepare_review_job_op`):** Enforces `pins_ok` and fails closed if any pinned candidate became inaccessible.
- **`src/superbrain/application/_skill_review_preflight.py` (`preflight_review`):** Already enforces `slot.last_terminal_outcome == "discarded"` + delta `has_w2_qualifying_signal(delta_events)` for W2 while restoring `evaluate_blocking_reason` precedence for post-cancelled retries (`test_sp4_2_runtime_pre_send_and_retry_reverification_and_case88_89`).
- **`src/superbrain/application/_skill_review_mcp.py` (`query_prepare_task_seam`):** Preserves unified window identity and surfaces `skill_review_pending` when a cancelled window has a recorded pending fallback (`has_cancelled_pending`, resolving `#584`).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Job spec containing `event_refs` is persisted atomically in CAS held by `job_id` inside `tx_admit_review_window`. |
| 2. Restore, rollback and migration rewind state | holds | Window slots, pins (`payload_digest`), and W1/W2 sequence numbers remain tied to durable kernel job records across restarts. |
| 3. Old binaries, old data, version fences | holds | `extract_job_admission_pins` handles optional `event_refs` cleanly and falls back to stored `window_event_refs` only when absent on legacy payloads. |
| 4. Every path to the same invariant | fixed here | Both initial execution and same-window retries read the same pinned `event_refs` from the job payload and check `query_prepare_task_seam` consistently. |
| 5. Concurrency, shutdown and cutoffs | holds | Concurrent late `record_session_event` calls after W1 admission cannot alter W1's execution input. |
| 6. Authority, identity and scope | fixed here | Each pinned item undergoes fresh live read-ACL + holder verification (`has_source_read_acl` & `is_source_blob_expired`) at execution time. |
| 7. Fail closed at limits and on the unknown | holds | Missing job payload blob or unreadable CAS holder sets `pins_ok=False` and aborts launch. |
| 8. What actually left, and to whom | fixed here | Guarantees `runner.prompts` on W1 contains zero post-admission events (`LATE_MARKER_BETA`), which can only be sent in W2 after W1 is `discarded`. |
| 9. The world outside the daemon | not applicable | Window event pinning and terminal W2 gating inspect SQLite store state (`capture_events`, `skill_review_slots`) rather than external filesystem/harness state. |
| 10. Evidence and oracles | fixed here | Verified via `test_f05` + `test_sp4_review_admission.py` + `test_sp4_review_input.py` and killed `F05` mutant bypassing `filter_snapshot_to_pinned` (`rc=1`, `LATE_MARKER_BETA` leaked). |
| 11. The document agrees with itself | holds | `window_no`, `source_window_digest`, `prepare_task` seam, and terminal outcomes agree across W1 and W2. |

---

## `F06` — Exact Event Holder, ACL, Expiry, Tombstone & Quarantine Verification

- **Files Changed:** `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_provenance.py`

### 1. Invariant
Every Event provenance read, expiry check, tombstone check, and read-ACL verification must bind strictly to the exact `capture_events` row and its `cas_holder_id` (`holder_kind='event'`) plus policy quarantine and session ownership, never inferring validity from another holder sharing the same CAS content digest.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_provenance.py` (`load_task_provenance`, `is_source_blob_expired`, `has_source_read_acl`):** Replaced raw `store.cas.read(p_dig)` with `live_event_record(...)` so Event hydration uses the canonical Event read contract; checked `not policy.is_quarantined(obs_ref)` before reading `task_handoffs.observed_ref` and validated backing event integrity; updated `is_source_blob_expired` for `source_ref.kind == "event"` to `JOIN capture_events AS e` with `cas_holders` on `(h.digest = e.payload_digest AND h.holder_kind = 'event' AND h.holder_id = e.cas_holder_id AND e.event_id = ? AND e.payload_digest = ?)` instead of digest-only matching.
- **`src/superbrain/storage/_skill_review_fence.py` (`event_read_acl_ok`):** Enforces `not policy.is_quarantined(source_ref.digest)`, `policy.allows(...)`, exact `(event_id, payload_digest)` lookup in `capture_events` returning `cas_holder_id`, `not is_tombstoned(conn, entity_kind="event", entity_id=holder_id)`, and `lookup_session_binding`.
- **`src/superbrain/storage/_sessions_sources.py` (`live_event_record`):** Checked; already enforces exact `cas_holder_id`, `cas_holders` expiry, and tombstones.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `capture_events.cas_holder_id` and `cas_holders` are committed together in `commit_staged_batch`. |
| 2. Restore, rollback and migration rewind state | holds | Tombstones and policy quarantines survive store reads and prevent revoked events from being resurrected via backup digests. |
| 3. Old binaries, old data, version fences | holds | Uses existing `capture_events.cas_holder_id` and `cas_holders` columns present across SP4 v14 schema. |
| 4. Every path to the same invariant | fixed here | Both admission (`list_eligible_exposed_events` -> `has_source_read_acl` + `is_source_blob_expired`) and execution hydration (`load_task_provenance` -> `live_event_record`, plus derived `task_handoffs.observed_ref`) enforce exact `cas_holder_id` and quarantine checks. |
| 5. Concurrency, shutdown and cutoffs | holds | Read-only SQLite checks use deterministic snapshots at execution/admission cutoff `now`. |
| 6. Authority, identity and scope | fixed here | Eliminates cross-entity digest spoofing where an unrelated `evidence` or sibling `event` DURABLE holder keeps an expired or tombstoned `event` alive. |
| 7. Fail closed at limits and on the unknown | holds | Missing `capture_events` row, missing `cas_holders` row, or expired cutoff returns expired/denied (`True`/`False`). |
| 8. What actually left, and to whom | fixed here | Ensures expired/revoked event payloads (`SHARED_EXPIRED_ITEM`) are excluded even when an active `DURABLE` holder shares the digest. |
| 9. The world outside the daemon | not applicable | CAS holder expiration and ACL checks inspect SQLite `cas_holders` / `capture_events` / `policy.db` tables only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f06` (`ACTIVE_VALID_ITEM` sent, `SHARED_EXPIRED_ITEM` excluded) and killed `F06` digest-only `is_source_blob_expired` mutant (`rc=1` on expired event with shared `DURABLE` holder). |
| 11. The document agrees with itself | holds | Matches `_sessions_sources.live_event_record` contract and SP2 retention/tombstone rules. |

---

## `F07` — Shared Canonical `submit_episode` Predicate

- **Files Changed:** `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`

### 1. Invariant
Admission preflight, pre-launch execution, fallback generation, and atomic commit verification must evaluate the exact same canonical predicate over committed `submit_episode` payloads so no duplicate review skill is ever drafted or committed after an agent has already stored or queued (`pending_approval`) a skill for the task.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_store.py` (`is_agent_skill_submission_payload`, `has_agent_submitted_skill_in_db`, `has_agent_submitted_skill`):** Defined a single helper `is_agent_skill_submission_payload` recognizing SP3 wire format (`skill_status in ("stored", "pending_approval")` with non-`None` `skill_ref`, fallback `status` only when `skill_status` is `None`), excluding `pin_changed`, `not_stored_policy`, and no-skill submissions. Reused by both `has_agent_submitted_skill` (admission/preflight/execution snapshot) and `has_agent_submitted_skill_in_db` (atomic commit tx).
- **`src/superbrain/storage/_skill_review_tx.py` & `src/superbrain/storage/_skill_review_commit.py` (`tx_check_succeed_preconditions`):** Both call `has_agent_submitted_skill_in_db(db, task_id=task_id, owner_id=owner_id)` inside the write transaction before committing `skill_revisions` / `skill_review_markers`, preventing concurrent races between MCP `submit_episode` and background review completion.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Committed `episodes` (`kind='submit_episode'`) are atomically committed and checked inside the review commit transaction. |
| 2. Restore, rollback and migration rewind state | holds | Evaluation inspects committed `episodes` / `agent_skills` tables in `brain.db` consistent with restored checkpoints. |
| 3. Old binaries, old data, version fences | fixed here | Preserves backward compatibility for legacy test payloads using `"status": "stored"` when `"skill_status"` is absent while supporting SP3 `"skill_status"`. |
| 4. Every path to the same invariant | fixed here | Preflight (`has_agent_submitted_skill`), provenance snapshot (`agent_submitted_skill`), and commit (`tx_check_succeed_preconditions` -> `has_agent_submitted_skill_in_db`) share `is_agent_skill_submission_payload`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent `submit_episode` completion before review commit is caught inside `tx_check_succeed_preconditions`, preventing duplicate draft creation. |
| 6. Authority, identity and scope | holds | Query binds strictly to `(task_id, owner_id)` and refuses unrelated owners or negative/pin-only controls. |
| 7. Fail closed at limits and on the unknown | holds | Malformed or unparseable JSON episode payloads safely return `False` without crashing transaction commit checks; valid `stored`/`pending_approval` with `skill_ref` block review. |
| 8. What actually left, and to whom | holds | Blocks duplicate post-submission review prompts from executing once an agent skill already exists or awaits approval. |
| 9. The world outside the daemon | not applicable | Predicate reads committed SQLite `episodes` rows written through kernel MCP handlers rather than external workspace files. |
| 10. Evidence and oracles | fixed here | Verified via `test_f07` across `stored`, `pending_approval`, `pin_changed`, `not_stored_policy`, and no-skill controls, and killed `F07` legacy-only mutant (`rc=1` at `test_sp4_remed_b_review_flow.py:622`). |
| 11. The document agrees with itself | holds | Aligns preflight, provenance hydration, fallback reason `agent_already_submitted_skill`, and atomic commit preconditions. |

---

## `F08` — Live Quota, Existing `(job_id, attempt)` Reservation & Policy Restore Lock

- **Files Changed:** `src/superbrain/application/_skill_review_context.py`, `src/superbrain/storage/_policy_skill_review_restore.py`

### 1. Invariant
Pre-launch quota evaluation for a job's live `(job_id, attempt)` reservation must check live `enabled` and `used_today <= max_reviews_per_day` (without self-blocking when `cap=1` on the already-counted reservation), fail closed when no live reservation exists or quota was reduced/disabled/DR-locked, and lock configured policy quota scopes across `restore_policy`.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`_evaluate_live_quota`):** Distinguishes jobs already holding an active live `(job_id, attempt)` reservation from fresh/released retries (`inv is None` or `inv.state != "reserved"` or `not inv.counted` fails closed with `0` remaining); for same-day live reservations verifies `qstat.enabled` and `qstat.used_today <= qstat.max_reviews_per_day` (allowing the 1st reserved invocation when `max_reviews_per_day=1` while blocking mid-flight disablement/reduction); for prior-day live reservations checks old-day lock absence and live `remaining > 0` for UTC rollover.
- **`src/superbrain/storage/_policy_skill_review_restore.py` (`_add_configured_quota_scopes`, `_lock_staged_scopes`, `SkillReviewPolicyRestoreStageHook.on_stage_policy`):** Extracted shared `_add_configured_quota_scopes` so BOTH live-missing/corrupt paths and normal live-present `restore_policy` carry-forward lock every configured `(owner_id, repo_id, today_utc)` in `skill_review_quota_configs` into `skill_review_accounting_locks`, even when backup and live invocations are identical.
- **`src/superbrain/storage/_policy_skill_review.py` (`reserve_skill_review_invocation`):** Checked; already enforces exact `(job_id, attempt)` reservation, `used_today > max_reviews_per_day`, and cross-day rollover checks.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Crash during reserved window preserves `(job_id, attempt)` `reserved` row cleanly in `policy.db` and converts to `outcome_unknown` on restore. |
| 2. Restore, rollback and migration rewind state | fixed here | `on_stage_policy` now locks all configured `skill_review_quota_configs` scopes for `today_utc` unconditionally on `restore_policy`, preventing un-reconciled post-restore spend even on same-state backup restores. |
| 3. Old binaries, old data, version fences | holds | Restore hook cleanly skips if `skill_review_quota_configs` or v11 review tables are absent. |
| 4. Every path to the same invariant | fixed here | Admission (`reserve_skill_review_invocation`), pre-launch staging (`_evaluate_live_quota`), prelaunch barrier (`_prelaunch_gate`), and `restore_policy` share identical `(enabled, max_reviews_per_day, locked, live reservation)` rules. |
| 5. Concurrency, shutdown and cutoffs | holds | `reserve_skill_review_invocation` and `_lock_scope_in_db` mutate inside `policy.db` `BEGIN IMMEDIATE` transactions. |
| 6. Authority, identity and scope | holds | Reservations and accounting locks are keyed by full `(owner_id, repo_id, utc_day)` and `(job_id, attempt, task_id)`. |
| 7. Fail closed at limits and on the unknown | fixed here | Disabling quota, reducing cap below `used_today`, missing/released reservation (`counted=False`), or active DR lock fails closed before spawn (`spawned=False, window_status="cancelled"`). |
| 8. What actually left, and to whom | holds | Prevents unbudgeted runner invocations from spawning when quota or DR lock disallows spend. |
| 9. The world outside the daemon | not applicable | Quota configs, reservations, and restore locks live purely inside SQLite `policy.db`. |
| 10. Evidence and oracles | fixed here | Verified via `test_f08` (cap=1 first run, exhaustion, UTC rollover, mid-flight disable, released-reservation retry, post-restore lock) + `test_policy_accounting.py`, and killed `F08` mutant (`rc=1` at `test_sp4_remed_b_review_flow.py:767`). |
| 11. The document agrees with itself | holds | `max_reviews_per_day=1` admission, pre-launch execution check, and `restore_policy` lock semantics match `_policy_restore.py`. |

---

## `F09` — Settlement Parity & Bounded Iterative JSON Nesting Pre-Check

- **Files Changed:** `src/superbrain/domain/improvement/review_output.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_finish.py`

### 1. Invariant
Pre-launch aborts must release quota (`counted=0, spawned=False`) while post-launch read/parse failures retain `counted=1, cost_usd="unknown"` idempotently across reconciliation and restart, and every untrusted JSON parser boundary must enforce its maximum nesting depth via an iterative lexical pre-check before invoking `json.loads`.

### 2. Sibling Sweep
- **`src/superbrain/domain/improvement/review_output.py` (`MAX_REVIEW_OUTPUT_DEPTH = 32`, `_check_json_nesting_depth`, `parse_review_output_v1`):** Added iterative lexical bracket/brace depth scanner `_check_json_nesting_depth` tracking JSON string literals and backslash escapes cleanly, raising `BrainError(ErrorCode.INVALID_INPUT, ...)` before `json.loads` when depth exceeds `MAX_REVIEW_OUTPUT_DEPTH` regardless of `sys.getrecursionlimit()`.
- **`src/superbrain/application/_skill_review_context.py` (`read_runner_output_bytes`):** Rejects symlink/missing files and `stat().st_size > MAX_REVIEW_OUTPUT_BYTES` prior to reading bytes into memory.
- **`src/superbrain/application/_skill_review_finish.py` (`finalize_review_job_op`):** Uses `DISCARD_PRELAUNCH_REASONS` when `not run_res.spawned` (releasing quota reservation cleanly) while post-launch `read_error`/`parse_error` preserves `counted=1, spawned=True, cost_usd="unknown"`.
- **`src/superbrain/core/_json_parse.py` & `scripts/gate.py`:** Checked cleanly (`F19` owned by Stream E `5876d58d`, untouched in Stream B; note `test_f09:L924` tests `core._json_parse.parse_json` alongside `parse_review_output_v1` and converges in Step 4 merge).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Post-launch settlement sets `counted=1, cost_usd='unknown'` before clearing window terminal state so `reconcile_skill_review_for_runtime` preserves `used_today=1` without double-counting. |
| 2. Restore, rollback and migration rewind state | holds | Settled `cost_usd='unknown', counted=1` rows survive policy carry-forward and cannot rewind to uncounted. |
| 3. Old binaries, old data, version fences | holds | Adds pure domain validation before `json.loads` with unchanged `skill_review_output_v1` wire schema. |
| 4. Every path to the same invariant | fixed here | Both `read_runner_output_bytes` (size/symlink bound) and `parse_review_output_v1` (`_check_json_nesting_depth` prior to `json.loads`) protect review output ingestion uniformly (and Stream E `5876d58d` covers `core/_json_parse.py` for wire payloads). |
| 5. Concurrency, shutdown and cutoffs | holds | Pre-launch cancellation (`not run_res.spawned`) releases quota once; post-launch read/parse errors never re-charge quota on retry or reconciliation. |
| 6. Authority, identity and scope | holds | Reads verified output file paths only (`not is_symlink() and is_file()`). |
| 7. Fail closed at limits and on the unknown | fixed here | Depth > 32, oversized byte counts (> `MAX_REVIEW_OUTPUT_BYTES`), and post-launch read errors fail closed as `INVALID_INPUT` / `counted=1, cost_usd='unknown'` before touching `json.loads`. |
| 8. What actually left, and to whom | holds | Malformed/hostile output never drafts a skill revision or leaks into `episodes`. |
| 9. The world outside the daemon | fixed here | Treats external runner output files as hostile untrusted input (bounded stat size + lexical depth before C-recursive `json.loads`). |
| 10. Evidence and oracles | fixed here | Verified Stream B surface directly (`F09_STREAM_B_DIRECT_OK` + `test_f09` lines 892-921/927-946 logic) and killed `F09` mutant bypassing `_check_json_nesting_depth` (`rc=1`, `json.loads` invoked); `test_f09:L924` (`core/_json_parse.parse_json`) awaits Step 4 merge with Stream E `5876d58d`. |
| 11. The document agrees with itself | holds | Matches `F19` bounded-JSON policy across Stream B and Stream E notes. |

---

## `F10` — Atomic Commit-Time Session Activity & Epoch Fence

- **Files Changed:** `src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`, `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`, `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`

### 1. Invariant
Every admitted review window must capture a durable session lifecycle/activity fence `(ended_at, lifecycle_count, lifecycle_max_rowid, unknown_ckpt_count)` at admission and reject stale commits inside the atomic write transaction (as well as pre-launch and restore paths) whenever the session was reopened, resumed, or re-closed after admission.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`read_session_activity_fence_conn`, `tx_verify_session_fence`):** Reads session lifecycle activity across `sessions.ended_at`, `capture_events` lifecycle kinds (`session_start`, `session_resumed`, `session_end`), and unknown checkpoints without fencing on `last_event_at` (preserving `F05` late `tool_post` events); `tx_verify_session_fence` reads the admitted job's CAS payload via `tx.read_held_blob(jrec.payload_digest, holder_id=job_id)` inside the active kernel transaction and compares its `session_fence` against live SQLite state.
- **`src/superbrain/ports/_skill_review_store.py` & `src/superbrain/storage/skill_review.py` (`read_session_activity_fence`):** Exposes typed fence lookup on `SkillReviewStorePort` / `SkillReviewStoreAdapter` for admission and pre-launch checks.
- **`src/superbrain/application/_skill_review_lifecycle.py` (`build_review_job_spec`) & `_skill_review_context.py` (`extract_job_admission_pins`):** Captures `session_fence` at admission and verifies live parity before runner staging/launch.
- **`src/superbrain/storage/_skill_review_tx.py` & `src/superbrain/storage/_skill_review_commit.py` (`tx_check_succeed_preconditions`):** Enforces `tx_verify_session_fence(db, job_id=job_id, session_ref=session_ref, tx=tx)` atomically inside the write transaction before creating any `skill_revisions` or `skill_review_markers` row.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Admission `session_fence` is committed atomically in the CAS job payload; post-commit checks run in the single commit write transaction. |
| 2. Restore, rollback and migration rewind state | holds | Restored/reopened sessions increment lifecycle events or alter `ended_at`, causing stale restored windows to fail the atomic fence check. |
| 3. Old binaries, old data, version fences | fixed here | `tx_verify_session_fence` verifies `session_fence` when present in `skill_review_job_v1` job payloads without breaking pre-remediation fixtures that omit `session_fence`. |
| 4. Every path to the same invariant | fixed here | Enforced across admission snapshot (`build_review_job_spec`), pre-launch gate (`extract_job_admission_pins` + `_prelaunch_gate`), and atomic commit (`tx_check_succeed_preconditions` in both `_skill_review_tx.py` and `_skill_review_commit.py`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Closes the race where session reopen + re-close happens during an in-flight external runner call (`_reopen_and_reclose` hook in `test_f10`) before draft commit. |
| 6. Authority, identity and scope | holds | Verifies the exact `session_ref` bound to `job_id` in `capture_events` / `sessions`. |
| 7. Fail closed at limits and on the unknown | holds | Missing job payload digest, unknown checkpoint transitions, or mismatched fence dictionary rejects commit (`window_status='discarded', result_ref=None`). |
| 8. What actually left, and to whom | holds | Even when an in-flight runner already finished, stale output cannot be committed into durable skill memory (`skill_revisions` = `0`, `read_marker` = `None`). |
| 9. The world outside the daemon | not applicable | Session lifecycle transitions are recorded strictly via `SessionStore` SQLite events inside `brain.db`. |
| 10. Evidence and oracles | fixed here | Verified via `test_f10` (unchanged session commits `succeeded_draft`, reopen+reclose discards with `0` `skill_revisions` and `None` marker) and killed `F10` bypass mutant (`rc=1`, `succeeded_draft` on reopened session). |
| 11. The document agrees with itself | holds | Matches `F04` (`session_reopen` barrier) and `F05` (late non-lifecycle `tool_post` excluded from W1 without breaking fence). |

---

## Verification Receipts

- **Test Seal Integrity (`test_lock.py check`):**
  - Pre & Post Py `3.11.9` (`v5`, `sp4-remediation-test-seal.v5.json`, `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`, `310` files): `{"ok": true}`
  - Pre & Post Py `3.14.3` + Mutants (`v6`, `sp4-remediation-test-seal.json`, `sha256:4c29a9fb755f07c8f19be9e2a77d242dc52134740425463a2fad30e9213be11c`, `310` files): `{"ok": true}`
- **Static & Size Gates (`Py 3.14.3` post final `src/` edit):**
  - `ruff check src tests scripts`: `All checks passed!` (`rc=0`)
  - `mypy --strict src`: `Success: no issues found in 362 source files` (`rc=0`)
  - `lint-imports`: `Contracts: 2 kept, 0 broken.` (`362 files, 2597 dependencies`, `rc=0`)
  - `src/**/*.py <= 600` LOC check: `OVER 600 LOC: []` (`_policy_skill_review_restore.py` = `599` LOC)
- **Test Suites (after final `src/` edit):**
  - **Python `3.14.3` (v6):**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 25.67s`** (`test_f04`, `test_f05`, `test_f06`, `test_f07`, `test_f08`, `test_f10`)
    - Direct Stream B `F09` check (`parse_review_output_v1` bounded lexical depth with `json.loads` forbidden + oversized payload + pre-launch release & post-launch unknown settlement parity): **`F09_STREAM_B_DIRECT_OK` + `F09_SETTLEMENT_PARITY_OK`** (`rc=0`; `test_f09:L924` `core._json_parse.parse_json` belongs to Stream E `5876d58d`, to be re-run in full after Step 4 convergence)
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 79.30s`**
  - **Python `3.11.9` (v5, post final `src/` edit; v6 modified only `test_sp4_remed_c_promotion.py`):**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 21.90s`**
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 104.48s`**
- **Isolated Single-Fault Behavioral Mutants (`run_mutants_b.py` on isolated temp copies, `PYTHONDONTWRITEBYTECODE=1`, `7/7` killed):**
  - `F04` (`_skill_review_finish.py` bypass `prelaunch_gate`): **`rc=1` KILLED** (`AssertionError: F04 barrier (acl_revoke) leaked runner invocation: calls=1`)
  - `F05` (`_skill_review_context.py` bypass `filter_snapshot_to_pinned`): **`rc=1` KILLED** (`AssertionError: F05: post-admission late event leaked into pinned W1 outbound payload`)
  - `F06` (`_skill_review_provenance.py` digest-only `is_source_blob_expired`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F06: digest-only match kept expired event alive`)
  - `F07` (`_skill_review_store.py` ignore `skill_status` in `is_agent_skill_submission_payload`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:622`)
  - `F08` (`_skill_review_context.py` bypass live `(job_id, attempt)` reservation check in `_evaluate_live_quota`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:767`)
  - `F09` (`review_output.py` bypass `_check_json_nesting_depth` in `parse_review_output_v1`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F09: unbounded json.loads invoked before lexical nesting-depth pre-check`)
  - `F10` (`_skill_review_fence.py` force `tx_verify_session_fence` `return True`): **`rc=1` KILLED** (`AssertionError: F10: stale window committed after session reopened+reclosed`)
