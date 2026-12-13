# SP4 Remediation Fix Notes — Stream B (`F04`–`F10` & `#614` Round-2 Remediation)

- **Branch / Baseline:** `swarm-sp4-stream-b-6c26a8d9` (branched from `9a6a49f5`, merged v3 `641efd3e`, v4 `44c2f3c6`, v5 `1c97f1db`, v6 `99a237a2`, v7 `31badb50`)
- **Active Test Seal Manifest:** `sp4-remediation-test-seal.json` (`sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files)
- **Scope:** Review Admission, Launch Synchronization, Provenance & Commit (`F04`–`F10`), Stage-2 Codex `#614` remediation (`#614` items 1–7), plus `#584` `query_prepare_task_seam` coordination fix for Stream A `F01`.

---

## `F04` — Synchronized Pre-Launch Barrier & Non-Blocking Daemon Worker

- **Files Changed:** `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_finish.py`, `src/superbrain/composition/_daemon_review_worker.py`, `src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`, `src/superbrain/storage/_skill_review_fence.py`

### 1. Invariant
Both direct owner-thread execution and off-thread daemon worker launch paths must enforce live authority, feature flags, quota/DR lock, O9 receipt freshness, session fence, restore/writer epoch, and worker generation/shutdown state atomically inside the launch boundary without blocking owner-thread health or sibling handlers during subprocess execution.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_exec.py` (`prepare_review_job_op`, `_prelaunch_gate`):** Reads live clock time dynamically via `job_svc._clock.now()`. On owner thread, verifies `restore_epoch`, `session_fence`, pinned candidates, ACLs, flags, quota/DR lock (`require_live_reservation=True`), and receipt TTL. On off-thread worker execution, delegates to `review_store.verify_launch_barrier(...)` rather than skipping SQLite rechecks.
- **`src/superbrain/storage/_skill_review_fence.py` & `storage/skill_review.py` (`verify_worker_launch_barrier`, `SkillReviewStoreAdapter.__init__` / `verify_launch_barrier`):** Caches immutable `DataRoot`, `schema_version`, and `cas_dir` paths at owner-thread construction (`__init__`) and opens short-lived read-only SQLite snapshots (`open_readonly`) on the worker thread to enforce `read_restore_epoch`, session state + `session_fence`, `policy_allows`, `repo_policy` (`manual_submission_enabled`, `post_session_review_enabled`), DR lock + quota lock + live `(job_id, attempt)` reservation (`state='reserved'`, `counted=1`), and exact-holder ACL/expiry across every pinned ref.
- **`src/superbrain/application/_skill_review_finish.py` (`run_prepared_review_subprocess`):** Invokes `prepared.prelaunch_gate()` immediately before `svc._review_runner.run(...)` and converts barrier aborts into `ReviewRunResult(spawned=False, ...)` with zero runner spawns.
- **`src/superbrain/composition/_daemon_review_worker.py` (`DaemonReviewWorker.step`, `_worker_gate`):** Holds `self._lock` across both generation/`_stopping` verification and fast local `orig_gate()` check (releasing before external `runner.run` subprocess execution) so shutdown/restore cannot race past the generation check before launch gating.
- **`src/superbrain/application/_skill_review_preflight.py` & `composition/_daemon_handoff_factory.py`:** Checked untouched; preflight preserves blocking reason ordering and daemon handoff delegates cleanly.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-launch gate aborts release live reservation before marking job cancelled, keeping `skill_review_invocations` consistent. |
| 2. Restore, rollback and migration rewind state | fixed here | Both owner-thread `_prelaunch_gate` and off-thread `verify_worker_launch_barrier` check `read_restore_epoch` + `writer_epoch` and DR lock immediately before launch. |
| 3. Old binaries, old data, version fences | not applicable | Barrier recheck uses existing v14/v11 SQLite schema, `restore_epoch.json`, and in-memory daemon generation with no new durable wire schema. |
| 4. Every path to the same invariant | fixed here | Direct `execute_review_job` and off-thread `DaemonReviewWorker` (`verify_launch_barrier`) enforce identical ACL, flag, quota/DR lock, receipt, epoch, and `session_fence` barriers. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `_worker_gate` holds `self._lock` across generation/`_stopping` and fast local `orig_gate()`, while long `runner.run` runs unlocked off the owner loop (`get_health <= 0.5s`). |
| 6. Authority, identity and scope | fixed here | Re-reads live `policy_allows`, `repo_policy`, `event_read_acl_ok`, and `writer_epoch` right before spawn on both owner and worker threads. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `pinned_refs`, missing `session_fence`, missing reservation row, or `read_restore_epoch` error fails closed with `0` spawns. |
| 8. What actually left, and to whom | holds | Zero prompt bytes leave the process when any barrier mutation occurs between staging and launch. |
| 9. The world outside the daemon | fixed here | Closes TOCTOU windows on both direct and worker threads where external policy/ACL/clock/session state changes after staging I/O. |
| 10. Evidence and oracles | fixed here | Verified via `test_f04` (health probe + all 6 barrier mutations) on Py `3.14.3` & `3.11.9` and killed isolated mutant (`calls=1`, `rc=1`). |
| 11. The document agrees with itself | holds | Direct and daemon paths now satisfy identical launch-barrier semantics matching this note; `ReviewRunRequest.prelaunch_gate` converges at Step 4. |

---

## `F05` — Pinned W1 Snapshot & Locked W2 Terminal/Trigger Rules

- **Files Changed:** `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_mcp.py`, `src/superbrain/application/skill_review.py`

### 1. Invariant
Every admitted review window must execute solely over the immutable `(event_ref, digest)` snapshot pinned at admission, failing closed when the job blob or pins are missing/corrupt and opening W2 strictly after a discarded W1 with qualifying delta signal.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_lifecycle.py` (`build_review_job_spec`):** Records pinned `event_refs` and `session_fence` in the admitted `skill_review_job_v1` CAS payload.
- **`src/superbrain/application/_skill_review_context.py` (`extract_job_admission_pins`, `filter_snapshot_to_pinned`):** Fails closed (`False, None, None`) whenever `raw_bytes is None`, `event_refs` is missing/empty/non-list, `ObjectRef` IDs mismatch `win.event_refs`, `source_window_digest` mismatches, or `session_fence` is missing/non-dict (eliminating ID-only fallback). `filter_snapshot_to_pinned` rejects everything when `pinned_refs is None` and admits candidates strictly matching `(kind, id, revision, digest)` in `pinned_refs` (removing `handoff_agent_patch` exemption).
- **`src/superbrain/application/_skill_review_exec.py` (`prepare_review_job_op`):** Aborts fail-closed (`binding_mismatch`) whenever `not pins_ok`.
- **`src/superbrain/application/_skill_review_preflight.py` (`preflight_review`):** Preserves W1 `discarded` + delta `has_w2_qualifying_signal` gating for W2 while keeping `evaluate_blocking_reason` fallback semantics on retries.
- **`src/superbrain/application/_skill_review_mcp.py` (`query_prepare_task_seam`):** Preserves `#584` `has_cancelled_pending` seam fix for Stream A `F01`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Job spec with `event_refs` and `session_fence` is committed atomically inside `tx_admit_review_window`. |
| 2. Restore, rollback and migration rewind state | fixed here | Missing held job CAS blobs after partial/stale restore fail closed (`pins_ok=False`) rather than falling back to ID matching. |
| 3. Old binaries, old data, version fences | fixed here | Requires explicit non-empty `event_refs` and dict `session_fence` in `skill_review_job_v1` payloads. |
| 4. Every path to the same invariant | fixed here | Both initial execution and same-window retries filter exclusively against the pinned `(kind, id, revision, digest)` tuple set. |
| 5. Concurrency, shutdown and cutoffs | holds | Concurrent late `record_session_event` calls or post-admission agent patches cannot enter an admitted W1 window. |
| 6. Authority, identity and scope | fixed here | Removes unpinned `handoff_agent_patch` pass-through; every candidate must match pinned `(kind, id, revision, digest)` and pass live ACL. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing job record, missing CAS payload (`raw_bytes is None`), or empty/malformed `event_refs` fails closed with `candidates=()`. |
| 8. What actually left, and to whom | fixed here | Guarantees `runner.prompts` on W1 excludes late events (`LATE_MARKER_BETA`) and unpinned items; W2 opens only after `discarded` W1. |
| 9. The world outside the daemon | not applicable | Window event pins and terminal W2 gating inspect committed SQLite store rows (`capture_events`, `skill_review_slots`) rather than external host files. |
| 10. Evidence and oracles | fixed here | Verified via `test_f05` + `test_sp4_review_admission.py` + `test_sp4_review_input.py` and killed `F05` mutant bypassing `filter_snapshot_to_pinned` (`rc=1`, `LATE_MARKER_BETA` leaked). |
| 11. The document agrees with itself | fixed here | Removes all legacy fallback language; missing blob/pins fail closed consistently across code and fix notes. |

---

## `F06` — Exact Event Holder, ACL, Expiry, Tombstone & Quarantine Verification

- **Files Changed:** `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_provenance.py`

### 1. Invariant
Every provenance read—across direct events, derived `task_handoffs.observed_ref` items, expiry checks, tombstones, and read ACLs—must require live authority, quarantine absence, and an unexpired non-tombstoned holder bound to the exact source row, failing closed whenever holder or event metadata is missing or mismatched.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`_select_event_rows`, `event_read_acl_ok`, `event_source_expired_conn`, `observed_handoff_blob_usable`):**
  - `_select_event_rows` binds `capture_events` + `session_task_events` on `(event_id, producer_stream, sequence)` whenever `task_id` / `session_ref` are supplied.
  - `event_read_acl_ok` fails closed when `source_ref.kind != "event"`, `capture_events` is absent, 0 rows match, or ANY matching row fails owner/repo/checkout/principal/tombstone/session-binding parity.
  - `event_source_expired_conn` fails closed (`True`) when CAS blob or `HOLDERS_TABLE` is absent, 0 matching rows exist, or ANY matching `capture_events` row lacks an active unexpired `holder_kind='event'` row on `cas_holder_id`.
  - `observed_handoff_blob_usable` verifies `task_handoffs.observed_ref` against `policy.is_quarantined`, `HOLDERS_TABLE` presence/expiry, and `policy.is_tombstoned` (failing closed if any `'event'` holder is expired/tombstoned or no live non-tombstoned holder exists).
- **`src/superbrain/storage/_skill_review_provenance.py` (`load_task_provenance`, `is_source_blob_expired`, `has_source_read_acl`):** Populates `backing_index` strictly when `live_event_record(...)` returns a live `ev_rec` (not when `ev_rec is None`), gates `observed_ref` with `observed_handoff_blob_usable`, and delegates `is_source_blob_expired` / `has_source_read_acl` cleanly to `_skill_review_fence.py`.
- **`src/superbrain/storage/_sessions_sources.py` (`live_event_record`):** Checked; already enforces exact `cas_holder_id`, `cas_holders` expiry, and tombstones.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `capture_events.cas_holder_id` and `cas_holders` are written atomically inside `commit_staged_batch`. |
| 2. Restore, rollback and migration rewind state | holds | Tombstones and quarantines block revoked events and derived handoffs across backup restores. |
| 3. Old binaries, old data, version fences | fixed here | Fails closed if `HOLDERS_TABLE` or `capture_events` schema metadata is absent rather than treating missing holder tables as valid. |
| 4. Every path to the same invariant | fixed here | Direct hydration (`live_event_record`), derived handoffs (`observed_handoff_blob_usable` + live `backing_index`), preflight (`is_source_blob_expired` / `has_source_read_acl`), and worker launch barrier all enforce exact holder/ACL/expiry. |
| 5. Concurrency, shutdown and cutoffs | holds | Read-only SQLite evaluations use deterministic cutoff `now`. |
| 6. Authority, identity and scope | fixed here | Binds `(task_id, session_ref, producer_stream, sequence)` when scoped and rejects whenever any matching source row is expired, tombstoned, quarantined, or unauthorized. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `HOLDERS_TABLE`, missing `capture_events`, unindexed `ev_rec=None` backing event, or non-`event` refs fail closed (`expired=True` / `acl=False`). |
| 8. What actually left, and to whom | fixed here | Excludes expired/revoked `SHARED_EXPIRED_ITEM` and expired/tombstoned `observed_ref` summaries even when unrelated `DURABLE` holders share the CAS digest. |
| 9. The world outside the daemon | not applicable | CAS holder expiration, quarantine, and ACL verification query SQLite `cas_holders`, `capture_events`, and `policy.db` tables only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f06` (`ACTIVE_VALID_ITEM` sent, `SHARED_EXPIRED_ITEM` excluded) + `test_sp4_review_input.py:test_sp4_2_stage2_observed_handoff_bound_fail_closed` and killed `F06` digest-only mutant (`rc=1`). |
| 11. The document agrees with itself | holds | Aligns `_sessions_sources.live_event_record`, `_skill_review_provenance.py`, and `_skill_review_fence.py`. |

---

## `F07` — Shared Canonical `submit_episode` Predicate

- **Files Changed:** `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`

### 1. Invariant
Admission preflight, pre-launch execution, fallback generation, and atomic commit verification must evaluate one canonical fail-closed predicate over committed `submit_episode` history so corrupt/over-nested rows never masquerade as absence of a submitted skill and duplicate review skills cannot draft or commit once an agent skill exists or awaits approval.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`exceed_json_depth`, `is_agent_skill_submission_payload`):** Enforces iterative `exceed_json_depth(text, max_depth=32)` before calling `json.loads`; returns `True` (fail closed = blocks review/commit) on over-nested payloads, `ValueError`/`TypeError`/`RecursionError`, or non-`dict` JSON values; returns `True` when `skill_status` (or fallback `status` when `skill_status is None`) is in `("stored", "pending_approval")` with `skill_ref is not None`, and `False` only for valid parsed dict non-submission controls (`pin_changed`, `not_stored_policy`, no-skill).
- **`src/superbrain/storage/_skill_review_store.py`, `_skill_review_tx.py`, `_skill_review_commit.py`:** `has_agent_submitted_skill` (admission/preflight/hydration) and `has_agent_submitted_skill_in_db` (called inside `tx_check_succeed_preconditions` across both candidate and no-candidate commit paths) share `is_agent_skill_submission_payload`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Committed `episodes` and `skill_submission_outcomes` are checked atomically inside the commit write tx. |
| 2. Restore, rollback and migration rewind state | holds | Evaluates committed `episodes` / `skill_submission_outcomes` in `brain.db` consistent with restored checkpoints. |
| 3. Old binaries, old data, version fences | holds | Supports legacy `"status": "stored"` when `"skill_status"` is absent alongside SP3 `"skill_status"`. |
| 4. Every path to the same invariant | fixed here | Preflight, provenance snapshot, and both commit paths (`_skill_review_tx.py` and `_skill_review_commit.py`) call `is_agent_skill_submission_payload`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent `submit_episode` commit before review commit is caught inside `tx_check_succeed_preconditions`. |
| 6. Authority, identity and scope | holds | Query scopes strictly to `(task_id, owner_id)` and excludes system worker principal `'system:worker:skill-review'`. |
| 7. Fail closed at limits and on the unknown | fixed here | Over-nested (>32), corrupt JSON, and non-`dict` submission rows fail closed (`True`, refusing review/commit) before hitting C-level `RecursionError`. |
| 8. What actually left, and to whom | holds | Blocks duplicate post-submission review prompts from running or committing when a valid or corrupt submission row exists. |
| 9. The world outside the daemon | not applicable | Evaluates committed SQLite `skill_submission_outcomes` / `episodes` rows only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f07` (`stored`, `pending_approval`, `pin_changed`, `not_stored_policy`, no-skill), direct corrupt/deep-JSON assertions, and killed `F07` mutant (`rc=1` at line 622). |
| 11. The document agrees with itself | holds | Matches `agent_already_submitted_skill` contract across admission, fallback, commit, and fix notes. |

---

## `F08` — Live Quota, Existing `(job_id, attempt)` Reservation & Policy Restore Lock

- **Files Changed:** `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_policy_skill_review_restore.py`

### 1. Invariant
Pre-launch gating and launch execution must require a live counted `reserved` invocation for exact `(job_id, attempt)` alongside live `enabled`/`max_reviews_per_day`/DR-lock parity (failing closed when reservation is missing, released, disabled, reduced below `used_today`, or locked), and `restore_policy` must lock configured quota scopes across `today_utc`.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`_evaluate_live_quota`, `build_live_context`):** Defaults `_evaluate_live_quota(..., require_live_reservation: bool = True)` to fail closed `(locked, 0)` when `inv is None` or `inv.state != "reserved"` or `not inv.counted`; pre-reservation calls before `reserve_provider_invocation_and_quota` explicitly pass `require_live_reservation=False` (so fresh `attempt=1` jobs reserve once and retries with released/settled `inv` fail closed), while `_prelaunch_gate` calls `build_live_context(..., require_live_reservation=True)` (mandatory live reservation at spawn!).
- **`src/superbrain/storage/_skill_review_fence.py` (`verify_worker_launch_barrier`):** Worker-thread launch barrier ALSO enforces `irow is not None and inv.state == "reserved" and inv.counted` + live `enabled`/`used_today <= max_reviews_per_day`/DR-lock checks.
- **`src/superbrain/storage/_policy_skill_review_restore.py` (`_add_configured_quota_scopes`, `_lock_staged_scopes`, `on_stage_policy`):** Locks every configured `(owner_id, repo_id, today_utc)` in `skill_review_quota_configs` on both live-present carry-forward and missing/corrupt restore paths.
- **`src/superbrain/storage/_policy_skill_review.py` (`reserve_skill_review_invocation`):** Checked; enforces exact `(job_id, attempt)`, `used_today > max_reviews_per_day`, and rollover checks.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Crash during `reserved` converts cleanly to `outcome_unknown` on restore. |
| 2. Restore, rollback and migration rewind state | fixed here | `on_stage_policy` locks all configured `skill_review_quota_configs` scopes on `today_utc` on every `restore_policy` run. |
| 3. Old binaries, old data, version fences | holds | Skips gracefully if `skill_review_quota_configs` / v11 tables do not exist in older policy snapshots. |
| 4. Every path to the same invariant | fixed here | Direct `_prelaunch_gate`, worker `verify_worker_launch_barrier`, and direct `_evaluate_live_quota` require live `(job_id, attempt)` reservation (`inv is None` -> `0`). |
| 5. Concurrency, shutdown and cutoffs | holds | Reservations and accounting locks execute inside `BEGIN IMMEDIATE` `policy.db` transactions. |
| 6. Authority, identity and scope | holds | Keyed strictly by `(owner_id, repo_id, utc_day)` and `(job_id, attempt, task_id)`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `inv` at launch (`require_live_reservation=True`), released reservation (`counted=False`), disabled config, reduced cap, or DR lock aborts launch (`0` spawns). |
| 8. What actually left, and to whom | holds | Blocks unbudgeted runner invocations from spawning. |
| 9. The world outside the daemon | not applicable | Quota state and reservations reside exclusively inside SQLite `policy.db`. |
| 10. Evidence and oracles | fixed here | Verified via `test_f08` + `test_policy_accounting.py` on Py `3.14.3` & `3.11.9` and killed `F08` mutant (`rc=1` at line 767). |
| 11. The document agrees with itself | holds | Admission reservation, `_evaluate_live_quota`, worker barrier, and `restore_policy` locking share one consistent contract. |

---

## `F09` — Settlement Parity & Bounded File/JSON Ingestion

- **Files Changed:** `src/superbrain/domain/improvement/review_output.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_finish.py`

### 1. Invariant
Pre-launch aborts must release quota (`counted=0, spawned=False`) while post-launch read/parse failures retain `counted=1, cost_usd="unknown"` idempotently across reconciliation and restart, and every untrusted runner output read and JSON parser boundary must enforce byte and lexical nesting bounds atomically without TOCTOU windows or C-recursive `json.loads`.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`read_runner_output_bytes`):** Rejects symlinks/non-files, opens `"rb"` once, verifies `stat.S_ISREG(os.fstat(fh.fileno()).st_mode)`, and performs bounded `fh.read(MAX_REVIEW_OUTPUT_BYTES + 1)` rejecting `len(data) > MAX_REVIEW_OUTPUT_BYTES` (closing the `stat` -> `read_bytes` TOCTOU window, and bounding `read_verified` too).
- **`src/superbrain/domain/improvement/review_output.py` (`MAX_REVIEW_OUTPUT_DEPTH = 32`, `_check_json_nesting_depth`, `parse_review_output_v1`):** Iterative lexical depth pre-check before `json.loads` safe at elevated `sys.getrecursionlimit()`.
- **`src/superbrain/application/_skill_review_finish.py` (`finalize_review_job_op`):** Preserves `DISCARD_PRELAUNCH_REASONS` quota release (`counted=0`) vs post-launch `counted=1, cost_usd="unknown"` settlement parity.
- **`src/superbrain/core/_json_parse.py` & `scripts/gate.py`:** Checked untouched (`F19` owned by Stream E `5876d58d`, converges in Step 4 merge).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Post-launch settlement commits `counted=1, cost_usd='unknown'` once and survives `reconcile_skill_review_for_runtime`. |
| 2. Restore, rollback and migration rewind state | holds | `outcome_unknown` and `cost_usd='unknown', counted=1` rows carry forward cleanly on restore. |
| 3. Old binaries, old data, version fences | holds | Wire `skill_review_output_v1` format unchanged; domain/reader checks validate bounds before decode. |
| 4. Every path to the same invariant | fixed here | Both `read_runner_output_bytes` (`read_verified` and file handle `fh.read(limit + 1)`) and `parse_review_output_v1` enforce byte & depth bounds. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Single open handle `os.fstat` + bounded `fh.read(MAX_REVIEW_OUTPUT_BYTES + 1)` closes concurrent file-growth/swap races between stat and read. |
| 6. Authority, identity and scope | fixed here | Rejects symlinks and non-regular files (`stat.S_ISREG`) via descriptor `fstat`. |
| 7. Fail closed at limits and on the unknown | fixed here | `len > MAX_REVIEW_OUTPUT_BYTES` (`read` boundary), depth `> 32`, and post-launch read errors fail closed as `INVALID_INPUT` / `counted=1, cost_usd='unknown'`. |
| 8. What actually left, and to whom | holds | Hostile/oversized/malformed output never drafts skills or leaks raw payload text into error envelopes. |
| 9. The world outside the daemon | fixed here | Treats external runner output files as hostile untrusted files susceptible to growth/replacement during read. |
| 10. Evidence and oracles | fixed here | Verified Stream B direct/parity (`DIRECT_EDGE_AND_F09_PARITY_OK`) + killed `F09` mutant (`rc=1`, `json.loads` invoked); `test_f09:L924` (`core._json_parse.parse_json`) awaits Step 4 merge with Stream E `5876d58d`. |
| 11. The document agrees with itself | holds | Matches `F19` bounded-JSON policy and settlement parity across Stream B and Stream E. |

---

## `F10` — Atomic Commit-Time Session Activity & Epoch Fence

- **Files Changed:** `src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`, `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`, `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`

### 1. Invariant
Every admitted review window must bind a durable session activity fence at admission and reject execution or atomic commit fail-closed whenever the job record, held job blob, or pinned `session_fence` is missing, unreadable, malformed, or mismatched against live session lifecycle state.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`read_session_activity_fence_conn`, `tx_verify_session_fence`):** `tx_verify_session_fence` fails closed (`return False`) whenever `tx is None`, `jrec is None`, `raw_bytes is None`, UTF-8/depth/JSON parse fails, payload is non-`dict`, or `payload.get("session_fence")` is not a `dict`; otherwise requires exact equality with live `read_session_activity_fence_conn(db, session_ref)`.
- **`src/superbrain/storage/_skill_review_tx.py` & `src/superbrain/storage/_skill_review_commit.py` (`tx_check_succeed_preconditions`):** Both candidate and no-candidate commit transactions invoke `tx_check_succeed_preconditions(..., tx=tx)` -> `tx_verify_session_fence(...)`, blocking stale window/marker commits when sessions reopen/resume/re-close.
- **`src/superbrain/application/_skill_review_context.py` (`extract_job_admission_pins`) & `_skill_review_exec.py` (`prepare_review_job_op`, `_prelaunch_gate`):** Enforces `isinstance(raw_fence, dict)` (`pins_ok=False` otherwise) and verifies live fence parity at prepare, pre-send, owner prelaunch gate, and worker prelaunch barrier.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Missing job/CAS blob (`jrec is None` or `raw_bytes is None`) fails closed inside `tx_verify_session_fence` (`False`). |
| 2. Restore, rollback and migration rewind state | fixed here | Rewound/reopened sessions mismatch pinned `session_fence` or fail missing-fence check fail-closed at commit. |
| 3. Old binaries, old data, version fences | fixed here | Requires explicit `dict` `session_fence` on `skill_review_job_v1` payloads cleanly across admission, launch, and commit. |
| 4. Every path to the same invariant | fixed here | Enforced across admission (`build_review_job_spec`), pre-send, owner & worker prelaunch gates, and both commit transactions (`_skill_review_tx.py`, `_skill_review_commit.py`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Blocks commits if session is reopened and re-closed concurrently during external runner execution (`test_f10`). |
| 6. Authority, identity and scope | holds | Verifies fence against `jrec.job_id` CAS payload and exact `session_ref`. |
| 7. Fail closed at limits and on the unknown | fixed here | `tx is None`, `jrec is None`, `raw_bytes is None`, deep/corrupt payload, and null/absent `session_fence` all return `False` (never `True`). |
| 8. What actually left, and to whom | holds | Prevents stale in-flight outputs from creating `skill_revisions` or `skill_review_markers` rows. |
| 9. The world outside the daemon | not applicable | Session lifecycle events live inside SQLite `sessions` / `capture_events` / `session_checkpoints` tables only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f10`, direct `tx_verify_session_fence(..., tx=None)` assertion, `76` legacy SP4 tests, and killed `F10` mutant (`rc=1` at line 996). |
| 11. The document agrees with itself | fixed here | Eliminates contradiction between missing-payload fail-closed guarantee and `tx_verify_session_fence` return values. |

---

## Verification Receipts

- **Test Seal Integrity (`test_lock.py check`, v7 `sp4-remediation-test-seal.json`, `sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files):**
  - Pre & Post Py `3.14.3` static + suites (`task-608`), post mutants (`task-620`), and Pre & Post Py `3.11.9` (`task-624`): `{"ok": true}`
- **Static & Size Gates (`Py 3.14.3` post final `src/` edit):**
  - `ruff check src tests scripts`: `All checks passed!` (`rc=0`)
  - `mypy --strict src`: `Success: no issues found in 362 source files` (`rc=0`)
  - `lint-imports`: `Contracts: 2 kept, 0 broken.` (`362 files, 2605 dependencies`, `rc=0`)
  - `src/**/*.py <= 600` LOC check: `OVER 600 LOC: []` (`_policy_skill_review_restore.py` = `599` LOC)
- **Dual-Python Test Parity (after final `src/` edit under v7):**
  - **Python `3.14.3`:**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 20.54s`** (`test_f04`, `test_f05`, `test_f06`, `test_f07`, `test_f08`, `test_f10`)
    - Direct `#614` + `F09` verification (`parse_review_output_v1` bounded lexical depth with `json.loads` forbidden, `is_agent_skill_submission_payload` deep/malformed/non-dict fail-closed, `tx_verify_session_fence(tx=None)` fail-closed, `F09` pre-launch release & post-launch unknown settlement parity): **`DIRECT_EDGE_AND_F09_PARITY_OK`** (`rc=0`; `test_f09:L924` `core._json_parse.parse_json` belongs to Stream E `5876d58d`, to be re-run in full after Step 4 convergence)
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 118.79s`**
  - **Python `3.11.9` (`uv run --locked --python 3.11`):**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 25.53s`**
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 97.74s`**
- **Isolated Single-Fault Behavioral Mutants (`run_mutants_b.py` on isolated temp copies, `PYTHONDONTWRITEBYTECODE=1`, `7/7` killed):**
  - `F04` (`_skill_review_finish.py` bypass `prelaunch_gate`): **`rc=1` KILLED** (`AssertionError: F04 barrier (acl_revoke) leaked runner invocation: calls=1`)
  - `F05` (`_skill_review_context.py` bypass `filter_snapshot_to_pinned`): **`rc=1` KILLED** (`AssertionError: F05: post-admission late event leaked into pinned W1 outbound payload`)
  - `F06` (`_skill_review_fence.py` digest-only `event_source_expired_conn`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F06: digest-only match kept expired event alive`)
  - `F07` (`_skill_review_fence.py` ignore `skill_status` in `is_agent_skill_submission_payload`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:622`)
  - `F08` (`_skill_review_context.py` bypass live `(job_id, attempt)` reservation check in `_evaluate_live_quota`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:767`)
  - `F09` (`review_output.py` bypass `_check_json_nesting_depth` in `parse_review_output_v1`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F09: unbounded json.loads invoked before lexical nesting-depth pre-check`)
  - `F10` (`_skill_review_fence.py` force `tx_verify_session_fence` `return True`): **`rc=1` KILLED** (`AssertionError: F10: stale window committed after session reopened+reclosed`)
