# SP4 Remediation Fix Notes — Stream B (`F04`–`F10`, `#614` & `#627`)

- **Branch / Baseline:** `swarm-sp4-stream-b-6c26a8d9` (branched from `9a6a49f5`, merged v3 `641efd3e`, v4 `44c2f3c6`, v5 `1c97f1db`, v6 `99a237a2`, v7 `31badb50`)
- **Active Test Seal Manifest:** `sp4-remediation-test-seal.json` (`sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files)
- **Scope:** Review Admission, Launch Synchronization, Provenance & Commit (`F04`–`F10`), Stage-2 Codex `#614` & `#627` remediations, plus `#584` `query_prepare_task_seam` coordination fix for Stream A `F01`.

---

## `F04` — Synchronized Pre-Launch Barrier & Non-Blocking Daemon Worker

- **Files Changed:** `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_finish.py`, `src/superbrain/composition/_daemon_review_worker.py`, `src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`, `src/superbrain/storage/_skill_review_fence.py`

### 1. Invariant
Both direct owner-thread execution and off-thread daemon worker launch paths must enforce the same live pre-launch predicates (authority, flags, terminal markers, `submit_episode`, quota/DR lock, O9 receipt freshness, session state/fence, restore/writer epoch, and worker generation/shutdown) immediately before spawn while keeping owner-thread `get_health` unblocked during subprocess execution.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_exec.py` (`prepare_review_job_op`, `_prelaunch_gate`):** Dynamically reads `job_svc._clock.now()`. On owner thread, enforces `restore_epoch`, `session_fence`, pinned candidates, `recheck_before_send` (ACLs, flags, terminal marker, `submit_episode`, quota/DR lock with `require_live_reservation=True`), and receipt TTL. On off-thread worker execution, delegates to `review_store.verify_launch_barrier(...)`.
- **`src/superbrain/storage/_skill_review_fence.py` & `storage/skill_review.py` (`verify_worker_launch_barrier`, `SkillReviewStoreAdapter`):** Caches immutable `DataRoot`, `schema_version`, and `cas_dir` on owner-thread init and opens short-lived read-only SQLite snapshots (`open_readonly`) on the worker thread enforcing `read_restore_epoch`, `sessions`, `session_fence`, `has_terminal_review_marker_in_db`, `has_agent_submitted_skill_in_db`, `policy_allows`, `repo_policy` flags, DR/quota lock + `(job_id, attempt)` reservation (`(owner_id, repo_id, task_id)` match + `state='reserved'` + `counted=1`), and per-pin `event_read_acl_ok` + `event_source_expired_conn`.
- **`src/superbrain/application/_skill_review_finish.py` (`run_prepared_review_subprocess`):** Calls `prepared.prelaunch_gate()` (`PreparedReviewExecution.prelaunch_gate`) immediately prior to `svc._review_runner.run(...)` (`ReviewRunRequest.prelaunch_gate` Step 1 wire-up merges in Step 4 with Stream A).
- **`src/superbrain/composition/_daemon_review_worker.py` (`DaemonReviewWorker.step`, `_worker_gate`):** Acquires `self._lock` strictly around lightweight integer/boolean `run_gen != self._generation or self._stopping` checks immediately BEFORE and AFTER calling `orig_gate()`, deliberately keeping SQLite reads, `command_argv_matcher`, and blocking `runner.run(...)` outside `self._lock` so `begin_stop()`, `is_drained`, and `step()` never block behind I/O or subprocesses.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-launch aborts release live reservation before marking job cancelled. |
| 2. Restore, rollback and migration rewind state | fixed here | Both owner `_prelaunch_gate` and worker `verify_worker_launch_barrier` verify live `read_restore_epoch`, `writer_epoch`, and DR lock before launch. |
| 3. Old binaries, old data, version fences | not applicable | Uses existing v14/v11 schema, `restore_epoch.json`, and in-memory daemon generation with no new wire schema. |
| 4. Every path to the same invariant | fixed here | Both direct owner execution and off-thread worker execution (`verify_worker_launch_barrier`) now check identical live predicates including `has_agent_submitted_skill_in_db` and `has_terminal_review_marker_in_db`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `_worker_gate` checks `_generation`/`_stopping` under `self._lock` both before and after `orig_gate()`, while keeping SQLite queries, `command_argv_matcher`, and `runner.run(...)` lock-free (`get_health <= 0.5s`); full `ReviewRunRequest.prelaunch_gate` child-spawn sync merges in Step 4. |
| 6. Authority, identity and scope | fixed here | Re-reads live `policy_allows`, `repo_policy`, `event_read_acl_ok`, and reservation scope right before launch. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `pinned_refs`, missing `session_fence`, missing/mismatched reservation, `history_unknown` marker, or corrupt `restore_epoch` fails closed (`0` spawns). |
| 8. What actually left, and to whom | holds | Zero prompt bytes cross into `runner.run` when any pre-launch barrier predicate fails; `ReviewRunRequest.prelaunch_gate` right at `Popen` converges at Step 4. |
| 9. The world outside the daemon | fixed here | Closes TOCTOU windows up to the `run_prepared_review_subprocess` pre-launch barrier on both owner and worker threads (with child-spawn `Popen` gate converging at Step 4). |
| 10. Evidence and oracles | fixed here | Verified via `test_f04` (health probe + all 6 barrier mutations) on Py `3.14.3` & `3.11.9` and killed `F04` mutant (`calls=1`, `rc=1`). |
| 11. The document agrees with itself | fixed here | Explicitly distinguishes `PreparedReviewExecution.prelaunch_gate` (enforced here) from `ReviewRunRequest.prelaunch_gate` (Step 4 A+B integration) and lock placement in `_worker_gate`. |

---

## `F05` — Pinned W1 Snapshot & Locked W2 Terminal/Trigger Rules

- **Files Changed:** `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/application/_skill_review_mcp.py`, `src/superbrain/application/skill_review.py`

### 1. Invariant
Every admitted review window must decode its admission-pinned `(event_ref, digest)` snapshot under bounded JSON depth and execute solely over those pinned items, failing closed on missing/corrupt/over-nested job blobs and opening W2 strictly after a discarded W1 with qualifying delta signal.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`extract_job_admission_pins`, `filter_snapshot_to_pinned`):** Calls `check_json_nesting_depth(text)` before `json.loads` and catches `(UnicodeDecodeError, ValueError, TypeError, RecursionError, BrainError)`; fails closed on missing `raw_bytes`, empty/non-list `event_refs`, ID/digest mismatch, or non-dict `session_fence`. `filter_snapshot_to_pinned` rejects everything when `pinned_refs is None` and filters strictly by `(kind, id, revision, digest)`.
- **`src/superbrain/application/_skill_review_lifecycle.py`, `_skill_review_exec.py`, `_skill_review_mcp.py`:** Preserves immutable `event_refs` + `session_fence` pins, enforces `not pins_ok` abort, and preserves `#584` `query_prepare_task_seam` `has_cancelled_pending`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Job spec with `event_refs` and `session_fence` commits atomically in `tx_admit_review_window`. |
| 2. Restore, rollback and migration rewind state | holds | Missing job blobs after partial/stale restore fail closed (`pins_ok=False`). |
| 3. Old binaries, old data, version fences | fixed here | Requires bounded valid `skill_review_job_v1` JSON with explicit `event_refs` and `session_fence`. |
| 4. Every path to the same invariant | holds | Initial execution, retry, and prelaunch barrier filter strictly against `(kind, id, revision, digest)`. |
| 5. Concurrency, shutdown and cutoffs | holds | Post-admission events or agent patches cannot enter an admitted W1 window. |
| 6. Authority, identity and scope | holds | Unpinned candidates (including `handoff_agent_patch`) are excluded cleanly. |
| 7. Fail closed at limits and on the unknown | fixed here | `extract_job_admission_pins` enforces `check_json_nesting_depth` before `json.loads` and catches `RecursionError`/`BrainError`. |
| 8. What actually left, and to whom | holds | W1 `runner.prompts` excludes post-admission events (`LATE_MARKER_BETA`); W2 runs only after `discarded` W1. |
| 9. The world outside the daemon | not applicable | Window event pins and terminal W2 gating inspect committed SQLite store rows (`capture_events`, `skill_review_slots`) only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f05` + `test_sp4_review_admission.py` + `test_sp4_review_input.py` and killed `F05` mutant (`rc=1`, `LATE_MARKER_BETA` leaked). |
| 11. The document agrees with itself | holds | Matches bounded parse, missing-blob fail-closed, and W1/W2 trigger rules across docs and code. |

---

## `F06` — Exact Event Holder, ACL, Expiry, Tombstone & Quarantine Verification

- **Files Changed:** `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_provenance.py`

### 1. Invariant
Every direct event provenance read, expiry check, tombstone check, and read ACL must require live authority, quarantine absence, and an unexpired non-tombstoned `'event'` holder bound to the exact source row, while derived `task_handoffs.observed_ref` reads must require live `'event'` holder(s) under v14 schema (rejecting unrelated holder kinds and missing metadata).

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`_select_event_rows`, `event_read_acl_ok`, `event_source_expired_conn`, `observed_handoff_blob_usable`):**
  - `_select_event_rows` binds `capture_events` + `session_task_events` on `(event_id, producer_stream, sequence)` when scoped.
  - `event_read_acl_ok` and `event_source_expired_conn` fail closed on missing tables/rows or ANY matching row lacking active unexpired non-tombstoned `'event'` holder/ACL/session binding.
  - `observed_handoff_blob_usable`: Because v14 `task_handoffs` stores `observed_ref` digest with no dedicated `cas_holder_id` column (`_sessions_worker.py` holds `observed_ref` under `holder_kind='event'`), strictly queries `WHERE digest = ? AND holder_kind = 'event'` (requiring `cas_exists(obs_ref)`, `not policy.is_quarantined(obs_ref)`, `len(rows) > 0`, and ALL `'event'` holders unexpired and non-tombstoned—never accepting `'evidence'`, `'artifact'`, `'lesson'`, `'proposal'`, or `'receipt'` holders).
- **`src/superbrain/storage/_skill_review_provenance.py` (`load_task_provenance`, `is_source_blob_expired`, `has_source_read_acl`):** Passes `store.cas.exists` into `observed_handoff_blob_usable`, populates `backing_index` only when `live_event_record` succeeds, and delegates expiry/ACL cleanly.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `capture_events.cas_holder_id` and `cas_holders` are committed together in `commit_staged_batch`. |
| 2. Restore, rollback and migration rewind state | holds | Tombstones and quarantines block revoked events and handoff blobs across backup restores. |
| 3. Old binaries, old data, version fences | holds | Fails closed when `HOLDERS_TABLE` or `capture_events` metadata is missing. |
| 4. Every path to the same invariant | fixed here | Direct hydration, derived `observed_ref` (`holder_kind='event'` only + live `backing_index`), preflight, and worker launch barrier enforce live `'event'` holders. |
| 5. Concurrency, shutdown and cutoffs | holds | Read-only SQLite checks use deterministic cutoff `now`. |
| 6. Authority, identity and scope | fixed here | Rejects unrelated holder kinds (`'evidence'`, etc.) sharing `observed_ref` digest (`observed_handoff_blob_usable` returns `False`). |
| 7. Fail closed at limits and on the unknown | holds | Missing CAS blob, 0 `'event'` holders, `ev_rec is None`, or non-`'event'` `source_ref` fails closed. |
| 8. What actually left, and to whom | holds | Excludes `SHARED_EXPIRED_ITEM` and expired/tombstoned `observed_ref` summaries from outbound review payloads. |
| 9. The world outside the daemon | not applicable | CAS holder expiration, quarantine, and ACL checks inspect SQLite `cas_holders`/`capture_events`/`policy.db` tables and local CAS blob presence only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f06` + `test_sp4_review_input.py:test_sp4_2_stage2_observed_handoff_bound_fail_closed` + direct `'evidence'`-only `obs_ref` control (`False`), and killed `F06` mutant (`rc=1`). |
| 11. The document agrees with itself | fixed here | Documents exact v14 `task_handoffs` schema constraint (`holder_kind='event'` enforcement) matching code behavior. |

---

## `F07` — Shared Canonical `submit_episode` Predicate

- **Files Changed:** `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`

### 1. Invariant
Admission preflight, pre-launch execution (owner & daemon worker), fallback generation, and atomic commit verification must evaluate one canonical fail-closed predicate over committed `submit_episode` history so corrupt, ambiguous, missing-`skill_ref`, or over-nested submission rows fail closed wherever evaluated.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_fence.py` (`is_agent_skill_submission_payload`, `has_agent_submitted_skill_in_db`):** Enforces `exceed_json_depth` (`<= 32`) before `json.loads`; separates `_CANONICAL_NON_SUBMISSION_SKILL_STATUSES = frozenset({"pin_changed", "not_stored_policy"})` from `_LEGACY_NON_SUBMISSION_STATUSES = frozenset({"pin_only", "pin_changed", "not_stored_policy"})`; returns `True` (fail closed) on parse/recursion/non-dict error, explicit `"status": null` / non-str `"status"` / unrecognized `"status"`, explicit `"skill_status": null` / non-str `"skill_status"` / unrecognized `"skill_status"` (including `{"skill_status": "pin_only"}`), or missing both status fields; returns `False` only when every present status field satisfies its exact format contract (`{"skill_status": "pin_changed"|"not_stored_policy"}` or legacy `{"status": "pin_only"|"pin_changed"|"not_stored_policy"}`). Shared across preflight, provenance hydration, both commit transactions (`_skill_review_tx.py`, `_skill_review_commit.py`), AND `verify_worker_launch_barrier` (`F04`).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Checked atomically against committed `episodes` / `skill_submission_outcomes` in write tx. |
| 2. Restore, rollback and migration rewind state | holds | Consistent with restored `brain.db` checkpoint history. |
| 3. Old binaries, old data, version fences | fixed here | Invalid `skill_status` values can never mask legacy `status in ("stored", "pending_approval")`. |
| 4. Every path to the same invariant | fixed here | Preflight, provenance, owner prelaunch gate, worker `verify_worker_launch_barrier`, and both commit transactions share `has_agent_submitted_skill_in_db`. |
| 5. Concurrency, shutdown and cutoffs | holds | Concurrent `submit_episode` commits during runner execution are blocked inside `tx_check_succeed_preconditions` and `verify_worker_launch_barrier`. |
| 6. Authority, identity and scope | holds | Scoped strictly to `(task_id, owner_id)` excluding `'system:worker:skill-review'`. |
| 7. Fail closed at limits and on the unknown | fixed here | `{"skill_status": "pin_only"}`, `{"skill_status": "pin_changed", "status": null}`, `{"skill_status": null, "status": "pin_changed"}`, `{"skill_status": "stored"}` without `skill_ref`, unknown legacy `"status"` strings, depth > 32, and malformed JSON all return `True` (`blocked`). |
| 8. What actually left, and to whom | holds | Blocks duplicate review runs or commits when an agent skill exists or submission state is corrupt. |
| 9. The world outside the daemon | not applicable | Evaluates SQLite `skill_submission_outcomes` / `episodes` rows only. |
| 10. Evidence and oracles | fixed here | Verified via `test_f07`, direct `#645` edge assertions (`{"skill_status": "pin_only"} -> True`, `{"status": "pin_only"} -> False`, `{"skill_status": "pin_changed", "status": null} -> True`, depth > 32), and killed `F07` mutant (`rc=1` at line 622). |
| 11. The document agrees with itself | holds | Matches `agent_already_submitted_skill` across all callers. |

---

## `F08` — Live Quota, Exact-Scope `(job_id, attempt)` Reservation & Restore Lock

- **Files Changed:** `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_exec.py`, `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_policy_skill_review_restore.py`

### 1. Invariant
Pre-launch gating and launch execution must require a live counted `reserved` invocation matching the window's exact `(job_id, attempt)` and `(owner_id, repo_id, task_id)` scope alongside live `enabled`/`max_reviews_per_day`/DR-lock parity, and `restore_policy` must lock configured quota scopes across `today_utc`.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`_evaluate_live_quota`, `build_live_context`):** Checks `(inv.owner_id, inv.repo_id, inv.task_id) == (win.owner_id, win.repo_id, win.task_id)` before accepting `inv`, failing closed `(locked, 0)` on any scope mismatch, missing reservation at launch (`require_live_reservation=True`), released/settled invocation, disabled quota, cap reduction below `used_today`, or DR lock.
- **`src/superbrain/storage/_skill_review_fence.py` (`verify_worker_launch_barrier`):** Worker launch barrier ALSO checks `(inv.owner_id, inv.repo_id, inv.task_id) == (owner_id, repo_id, task_id)` and `inv.state == 'reserved' and inv.counted`.
- **`src/superbrain/storage/_policy_skill_review_restore.py`:** Locks configured `skill_review_quota_configs` scopes for `today_utc` unconditionally on `restore_policy`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Crashed `reserved` rows convert cleanly to `outcome_unknown` on restore. |
| 2. Restore, rollback and migration rewind state | holds | `on_stage_policy` locks configured `skill_review_quota_configs` for `today_utc` on every restore. |
| 3. Old binaries, old data, version fences | holds | Gracefully handles older snapshots without `skill_review_quota_configs`. |
| 4. Every path to the same invariant | fixed here | Direct `_evaluate_live_quota`, owner `_prelaunch_gate`, and worker `verify_worker_launch_barrier` all enforce exact `(owner_id, repo_id, task_id)` + `(job_id, attempt)` parity. |
| 5. Concurrency, shutdown and cutoffs | holds | Policy mutations and locks commit inside `BEGIN IMMEDIATE` `policy.db` transactions. |
| 6. Authority, identity and scope | fixed here | Rejects restored or cross-scope `(job_id, attempt)` reservations whose `(owner_id, repo_id, task_id)` mismatches the admitted window. |
| 7. Fail closed at limits and on the unknown | fixed here | Scope mismatch, missing `inv` at launch, released reservation, disabled config, or DR lock aborts launch (`0` spawns). |
| 8. What actually left, and to whom | holds | Prevents unbudgeted or cross-scope runner launches. |
| 9. The world outside the daemon | not applicable | Quota configs, reservations, and restore locks live exclusively inside SQLite `policy.db`. |
| 10. Evidence and oracles | fixed here | Verified via `test_f08` + `test_policy_accounting.py` on Py `3.14.3` & `3.11.9` and killed `F08` mutant (`rc=1` at line 767). |
| 11. The document agrees with itself | holds | Admission reservation, owner/worker prelaunch gates, and `restore_policy` locks enforce matching scopes. |

---

## `F09` — Settlement Parity & Bounded No-Follow File/JSON Ingestion

- **Files Changed:** `src/superbrain/domain/improvement/review_output.py`, `src/superbrain/application/_skill_review_context.py`, `src/superbrain/application/_skill_review_finish.py`

### 1. Invariant
Pre-launch aborts must release quota (`counted=0, spawned=False`) while post-launch read/parse failures retain `counted=1, cost_usd="unknown"` idempotently, and every runner output open/read and JSON parser boundary must prevent symlink/reparse swaps and enforce byte and lexical nesting bounds before `json.loads`.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_context.py` (`_open_regular_nofollow_ro`, `read_runner_output_bytes`):** Verifies no symlink/Win32 reparse point across `out_path` and its ancestors via `os.lstat`, opens via `os.open(out_path, os.O_RDONLY | O_NOFOLLOW | O_BINARY)`, confirms `os.fstat(fd)` matches `(lst.st_dev, lst.st_ino)` and `stat.S_ISREG`, and performs bounded `fh.read(MAX_REVIEW_OUTPUT_BYTES + 1)` rejecting `> MAX_REVIEW_OUTPUT_BYTES` (also bounding `read_verified`).
- **`src/superbrain/domain/improvement/review_output.py` (`check_json_nesting_depth`, `parse_review_output_v1`):** Enforces iterative lexical nesting check (`<= 32`) prior to `json.loads`.
- **`src/superbrain/application/_skill_review_finish.py` (`finalize_review_job_op`):** Preserves pre-launch `counted=0` vs post-launch `counted=1, cost_usd="unknown"` settlement parity.
- **`src/superbrain/core/_json_parse.py` & `scripts/gate.py`:** Checked untouched (`F19` owned by Stream E `5876d58d`, converges in Step 4 merge).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Post-launch `counted=1, cost_usd='unknown'` survives `reconcile_skill_review_for_runtime`. |
| 2. Restore, rollback and migration rewind state | holds | Settled `cost_usd='unknown', counted=1` rows carry forward cleanly across restore. |
| 3. Old binaries, old data, version fences | holds | Wire `skill_review_output_v1` format unchanged. |
| 4. Every path to the same invariant | fixed here | Both `read_verified` and file handle `_open_regular_nofollow_ro` + `parse_review_output_v1` enforce byte, handle, and depth bounds. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Ancestor `os.lstat` checks plus `O_NOFOLLOW` / `os.fstat` `(st_dev, st_ino)` parity + bounded `fh.read(MAX_REVIEW_OUTPUT_BYTES + 1)` in `application/` close concurrent target-file swap/growth TOCTOU races cleanly. |
| 6. Authority, identity and scope | fixed here | Rejects symlinks, junctions/reparse points, and non-regular files via ancestor `lstat` + target `O_NOFOLLOW`/`fstat`. |
| 7. Fail closed at limits and on the unknown | holds | Oversized outputs, unsafe paths, depth > 32, and post-launch read errors fail closed as `INVALID_INPUT` / `counted=1, cost_usd='unknown'`. |
| 8. What actually left, and to whom | holds | Hostile runner files cannot draft skills or leak raw content into errors. |
| 9. The world outside the daemon | fixed here | Ancestor `os.lstat` + `O_NOFOLLOW`/`os.fstat` target binding defends against external output-file swaps and concurrent file growth (`O_NOFOLLOW` on POSIX; handle `fstat` ID check on Win32 without directory-fd open). |
| 10. Evidence and oracles | fixed here | Verified via `DIRECT_627_EDGE_AND_F09_PARITY_OK` + killed `F09` mutant (`rc=1`, `json.loads` invoked); `test_f09:L924` (`core._json_parse.parse_json`) converges with Stream E `5876d58d` in Step 4. |
| 11. The document agrees with itself | holds | Aligns `F09` and Stream E `F19` bounded-read/JSON invariants. |

---

## `F10` — Atomic Commit-Time Session Activity & Epoch Fence

- **Files Changed:** `src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`, `src/superbrain/storage/_skill_review_fence.py`, `src/superbrain/storage/_skill_review_store.py`, `src/superbrain/storage/_skill_review_tx.py`, `src/superbrain/storage/_skill_review_commit.py`, `src/superbrain/application/_skill_review_lifecycle.py`, `src/superbrain/application/_skill_review_context.py`

### 1. Invariant
Every successful review commit must atomically verify the admission-pinned session activity fence regardless of `sessions` table presence, rejecting execution or commit fail-closed whenever the fence, job record, or CAS payload is missing, corrupt, or mismatched against live session lifecycle state.

### 2. Sibling Sweep
- **`src/superbrain/storage/_skill_review_store.py` (`tx_check_succeed_preconditions`):** Unconditionally runs `if not tx_verify_session_fence(db, job_id=win.job_id, session_ref=win.session_ref, tx=tx): return "session_reopened"` BEFORE `if has_table(db, "sessions"):` so missing `sessions` table cannot skip fence verification on either candidate or no-candidate commit transactions (`_skill_review_tx.py`, `_skill_review_commit.py`).
- **`src/superbrain/storage/_skill_review_fence.py` (`tx_verify_session_fence`, `read_session_activity_fence_conn`):** Fails closed on `tx is None`, `jrec is None`, `raw_bytes is None`, depth/JSON failure, non-dict payload, or non-dict `session_fence`.

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Missing job or held CAS blob fails closed (`False`) inside atomic commit tx. |
| 2. Restore, rollback and migration rewind state | holds | Rewound/reopened sessions or absent fence data fail closed at commit. |
| 3. Old binaries, old data, version fences | holds | Requires explicit `dict` `session_fence` across admission, owner/worker launch, and commit. |
| 4. Every path to the same invariant | fixed here | `tx_verify_session_fence` executes unconditionally in `tx_check_succeed_preconditions` regardless of `sessions` table presence on both `_skill_review_tx.py` and `_skill_review_commit.py`. |
| 5. Concurrency, shutdown and cutoffs | holds | Session reopen + re-close during runner execution fails commit (`window_status='discarded', result_ref=None`). |
| 6. Authority, identity and scope | holds | Verifies fence directly from `jrec.job_id` CAS payload and bound `session_ref`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `sessions` table, missing `jrec`/`raw_bytes`, `tx=None`, or absent `session_fence` all fail closed (`session_reopened`). |
| 8. What actually left, and to whom | holds | Stale outputs write `0` `skill_revisions` and `None` marker. |
| 9. The world outside the daemon | not applicable | Session lifecycle and fence state reside strictly in SQLite `brain.db`. |
| 10. Evidence and oracles | fixed here | Verified via `test_f10`, direct `tx_check_succeed_preconditions` check without `sessions` table (`"session_reopened"`), `76` legacy SP4 tests, and killed `F10` mutant (`rc=1` at line 996). |
| 11. The document agrees with itself | holds | Matches unconditional commit-time fence invariant across code and fix notes. |

---

## Verification Receipts

- **Test Seal Integrity (`test_lock.py check`, `sp4-remediation-test-seal.v7.json`, `sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files):**
  - Pre & Post Py `3.14.3` static/suites, mutants, and Py `3.11.9` suites (`task-757`): `{"ok": true}`
- **Static & Size Gates (`Py 3.14.3` post final `src/` edit):**
  - `ruff check src tests scripts`: `All checks passed!` (`rc=0`)
  - `mypy --strict src`: `Success: no issues found in 362 source files` (`rc=0`)
  - `lint-imports`: `Contracts: 2 kept, 0 broken.` (`362 files, 2605 dependencies`, `rc=0`)
  - `src/**/*.py <= 600` LOC check: `OVER 600 LOC: []` (`_policy_skill_review_restore.py` = `599` LOC)
- **Dual-Python Test Parity (after final `src/` edit under v7, `task-757`):**
  - **Python `3.14.3`:**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 15.67s`** (`test_f04`, `test_f05`, `test_f06`, `test_f07`, `test_f08`, `test_f10`)
    - Direct `#645` + `#627` + `F09` verification (`F07_645_EDGE_OK` + `DIRECT_627_EDGE_AND_F09_PARITY_OK`: `parse_review_output_v1` bounded lexical depth with `json.loads` forbidden, `is_agent_skill_submission_payload` explicit-`null`/pin-only-format/unknown-legacy/missing-`skill_ref`/deep/corrupt fail-closed, `tx_check_succeed_preconditions` missing-`sessions` fail-closed, `observed_handoff_blob_usable` `'evidence'`-only holder rejection, `F09` pre-launch release & post-launch unknown settlement parity): `rc=0` (`test_f09:L924` `core._json_parse.parse_json` converges with Stream E `4add530c` in Step 4)
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 63.56s`**
  - **Python `3.11.9` (`uv run --locked --python 3.11`):**
    - `pytest tests/integration/test_sp4_remed_b_review_flow.py -k "not test_f09" -q --tb=short`: **`6 passed, 1 deselected in 14.67s`**
    - `pytest tests/integration/test_sp4_review_admission.py tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py tests/storage/test_policy_accounting.py -q --tb=short`: **`76 passed in 72.71s`**
- **Isolated Single-Fault Behavioral Mutants (`run_mutants_b.py` on isolated temp copies, `PYTHONDONTWRITEBYTECODE=1`, `7/7` killed, `task-757`):**
  - `F04` (`_skill_review_finish.py` bypass `prelaunch_gate`): **`rc=1` KILLED** (`AssertionError: F04 barrier (acl_revoke) leaked runner invocation: calls=1`, `3.54s`)
  - `F05` (`_skill_review_context.py` bypass `filter_snapshot_to_pinned`): **`rc=1` KILLED** (`AssertionError: F05: post-admission late event leaked into pinned W1 outbound payload`, `1.18s`)
  - `F06` (`_skill_review_fence.py` digest-only `event_source_expired_conn`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F06: digest-only match kept expired event alive`, `0.69s`)
  - `F07` (`_skill_review_fence.py` legacy-only `is_agent_skill_submission_payload`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:622`, `1.02s`)
  - `F08` (`_skill_review_context.py` bypass live `(job_id, attempt)` reservation check in `_evaluate_live_quota`): **`rc=1` KILLED** (`AssertionError` at `test_sp4_remed_b_review_flow.py:767`, `0.98s`)
  - `F09` (`review_output.py` bypass `_check_json_nesting_depth` in `parse_review_output_v1`): unmutated **`rc=0`**, mutated **`rc=1` KILLED** (`AssertionError: F09: unbounded json.loads invoked before lexical nesting-depth pre-check`)
  - `F10` (`_skill_review_fence.py` force `tx_verify_session_fence` `return True`): **`rc=1` KILLED** (`AssertionError: F10: stale window committed after session reopened+reclosed`, `1.82s`)

---

## Step 4 A+B Convergence — `ReviewRunRequest.prelaunch_gate` Synchronized at Runner `Popen` Boundary

- **Files Changed:** `src/superbrain/application/_skill_review_finish.py` (`run_prepared_review_subprocess`), `docs/notes/2026-12-11-sp4-remed-stream-b.md`

### 1. Invariant
Every prelaunch authorization, policy, epoch, receipt, or session barrier evaluated before runner dispatch must remain re-enforced right at child process spawn, preserving the exact failing barrier reason and zero child spawns if state drifts after staging starts.

### 2. Sibling Sweep
- **`src/superbrain/application/_skill_review_finish.py` (`run_prepared_review_subprocess`):** Preserves the fast-path `gate_fn()` pre-check before touching `prepared.review_runner.run(...)`, wraps `prepared.request.prelaunch_gate` inside `_inner_gate() -> bool` (`orig_req_gate` first if set, then `gate_fn()`, capturing concrete error strings into `inner_err`), passes `replace(prepared.request, prelaunch_gate=_inner_gate)`, and restores `(ReviewProfileVerdict(UNKNOWN, inner_err[-1]), fallback_reason=inner_err[-1])` whenever the runner returns `(spawned=False, fallback_reason="prelaunch_gate_blocked")`.
- **`src/superbrain/application/_skill_review_exec.py` (`execute_review_job_op`) & `src/superbrain/composition/_daemon_review_worker.py` (`_worker_gate`):** Both sync and daemon paths execute through `run_prepared_review_subprocess(prepared)` so both callers inherit spawn-boundary re-enforcement uniformly without touching `_daemon_handoff_factory.py` or `review_profile.py`.
- **`src/superbrain/adapters/harness/review_profile.py` (`GuardedReviewRunner._invoke_spawn`):** Already invokes `request.prelaunch_gate()` after staging input/scratch/isolated-home and input-dir identity verification right before `_custom_spawn_fn` / `spawn_bounded_process_observed` (`0` edits needed).

### 3. Lens Table
| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Fast-path prelaunch error returns `spawned=False` before staging/runner work; pre-spawn drift blocks before `Popen` for clean pre-launch settlement release. |
| 2. Restore, rollback and migration rewind state | holds | Epoch/flag/quota rewind occurring during runner staging triggers `_inner_gate` inside `_invoke_spawn` and aborts before spawn. |
| 3. Old binaries, old data, version fences | holds | Reuses existing `ReviewRunRequest.prelaunch_gate: Callable[[], bool] | None` contract without changing request serialization or adapter protocols. |
| 4. Every path to the same invariant | fixed here | Both `execute_review_job_op` and `_daemon_review_worker.py` dispatch via `run_prepared_review_subprocess`, closing the staging-to-`Popen` TOCTOU window on both paths. |
| 5. Concurrency, shutdown and cutoffs | holds | Concurrent writer/policy/flag/session mutations mid-staging abort spawn inside `_invoke_spawn` right before `Popen`. |
| 6. Authority, identity and scope | holds | Preserves any pre-existing `prepared.request.prelaunch_gate` check ahead of `prepared.prelaunch_gate` and forwards the exact failing gate error string. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`None` `gate_fn()` error fails closed (`False` at runner -> `spawned=False`, concrete `inner_err[-1]` fallback reason). |
| 8. What actually left, and to whom | holds | Zero subprocesses, env vars, or prompts reach `Popen` once `_inner_gate()` rejects. |
| 9. The world outside the daemon | fixed here | Tested against real `GuardedReviewRunner` staging and `Popen` child-spawn boundary (`0` lines in `spawns.log`). |
| 10. Evidence and oracles | fixed here | Verified on both Python `3.14.3` & `3.11.9` (`217 passed`), static gates, `F04` mutant kill, and isolated Step 4 pre-`Popen` drift test + mutant kill (`rc=0` -> `rc=1`). |
| 11. The document agrees with itself | holds | Matches `GuardedReviewRunner._invoke_spawn` `prelaunch_gate` contract and Stream B `F04` synchronized launch-gate invariant. |

---

## Step 4 A+B Convergence Verification Receipts (Unified v8 Baseline)

- **Test Seal Integrity (`test_lock.py check`, unified v8 manifest, `sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, `310` files):** `{"ok": true}` before Py `3.14.3`, before & after Py `3.11.9`.
- **Static & Size Gates (`Py 3.14.3` after final `src/` edit):**
  - `ruff check src tests scripts`: `All checks passed!` (`rc=0`)
  - `mypy --strict src`: `Success: no issues found in 363 source files` (`rc=0`)
  - `lint-imports`: `Contracts: 2 kept, 0 broken.` (`363 files, 2627 dependencies`, `rc=0`)
  - `src/**/*.py <= 600` LOC check: `LOC_BAD: []`
- **Dual-Python Combined A+B Test Suite (`test_sp4_remed_a_o9_daemon.py`, `test_sp4_remed_b_review_flow.py`, `test_sp4_review_input.py`, `test_sp4_review_admission.py`, `test_sp4_review_commit_restore.py`, `test_sp4_review_host_profile.py`):**
  - **Python `3.14.3`:** **`217 passed in 152.01s (0:02:32)`** (`rc=0`)
  - **Python `3.11.9` (`uv run --locked --python 3.11`):** **`217 passed in 207.87s (0:03:27)`** (`rc=0`, `.venv` restored to `3.14.3` cleanly)
- **Isolated Step 4 Pre-`Popen` Drift Test & Single-Fault Mutants (`PYTHONDONTWRITEBYTECODE=1` on TEMP copy):**
  - Step 4 `Popen`-boundary drift (`_skill_review_finish.py` skip `replace(prepared.request, prelaunch_gate=_inner_gate)`): unmutated **`rc=0`** (`1 passed in 0.51s`, `0` spawns, `fallback_reason == "review_flag_disabled"`), mutated **`rc=1` KILLED** (`1 failed in 0.63s`).
  - `F04` (`_skill_review_finish.py` bypass `prelaunch_gate`): **`rc=1` KILLED** (`AssertionError: F04 barrier (acl_revoke) leaked runner invocation: calls=1`).
