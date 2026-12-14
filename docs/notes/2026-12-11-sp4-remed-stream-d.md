# SP4 Remediation · Stream D (`F16`–`F18`) Fix Notes & Evidence

- **Scope:** Fixture Phase (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, `docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`). Live `--mode native` execution is reserved for Step 5 after Streams A/B/C/E converge.
- **Verified Code SHA (`CODE_SHA`):** `a8fd12152adef8d3feca2c7afb4c49ac1f3fc704` (`fixture-m2-receipt.json` records this exact `code_sha` with zero subsequent code edits).
- **Oracle Seal:** Merged unified v8 reseal (`8149d27d888a380d597fab56b0906d46ae092ec2`, manifest `<SEAL_DIR>/sp4-remediation-test-seal.json`, digest `sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, `310` files); `test_lock.py check` verified `ok: true` before and after verification.
- **MCP Delivery Gap (`bug-proof-testing`):** No `ensemble_super_brain` MCP tool was attached in this worker harness; applied the full local skill (`<SKILL_ROOT>/bug-proof-testing/SKILL.md`) and repo remediation ledger (`docs/notes/2026-12-10-sp4-remediation-ledger.md`).

---

## Finding `F16` · Strict Native vs Fixture Separation & Registered Observer Gate

### 1. Invariant
A native verification context or gate receipt must verify all host, observer-channel, independent build-digest allowlist, TTL, default-daemon-wiring, and layer-2 invariants fail-closed against live runtime evidence, and must never self-authorize from the receipt or admit/emit fixture-synthesized provenance labels.

### 2. Sibling Sweep
- `scripts/_m2_helpers.py:resolve_independent_accepted_build_digests` & `build_native_o9_review_context`: previously checked only `receipt_kind == NATIVE`, `host_version`, and `profile_config_digest`, omitting `verify_review_host_receipt(...)`, synthetic label checks, and independent build-digest allowlist enforcement (previously self-authorizing `{rcpt.build_digest}`). Fixed to require an explicit `accepted_build_digests` arg, `SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS` env, or `repo_root/review_accepted_build_digests.json` (failing closed when missing/empty), reject synthetic/fixture labels across `receipt_id`/`observer_channel_id`/`build_digest`, and run `verify_review_host_receipt(...)` with `DEFAULT_OBSERVER_CHANNEL_ID` and `DEFAULT_RECEIPT_MAX_AGE_S`.
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`--mode fixture`): previously emitted `"receipt_kind_for_gate": "synthetic_native_for_fixture_control"` and initialized `live_layer2_verified = True`. Fixed `_make_fixture_driver_o9_receipt` default to `ReviewReceiptKind.FIXTURE`, isolated the in-memory `_FixtureReviewRunner` draft-commit control inside `_make_fixture_draft_sim_hooks` (strictly asserted `not is_native`), set `"receipt_kind_for_gate": "fixture"`, and set `live_layer2_verified = False` in fixture mode (`bool(is_native and len(l2_verified_targets) == 4 and all(l2_verified_targets.values()))`).
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`--mode native`): resolves `eff_native_builds` independently via `resolve_independent_accepted_build_digests`, writes `sorted(eff_native_builds)` (never `[rcpt.build_digest]`) and `rcpt` to `data_root`, passes `hooks=None` (real default daemon config), probes live `codex` version, checks `native_gate_ok` (observer, `rcpt.build_digest in eff_native_builds`, non-synthetic `receipt_id`/`observer_channel_id`/`build_digest`/`model`, `hooks is None`, `live_l2_ok`), and requires all 4 live Layer-2 checks to pass.
- `src/superbrain/domain/improvement/review_input.py:verify_review_profile_receipt` and `src/superbrain/adapters/harness/_receipt_verify.py:verify_review_host_receipt`: checked; already enforce `allow_fixture=False`, observer-channel registration, build-digest membership, and TTL.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | not applicable | `build_native_o9_review_context` and `run_m2_rehearsal` write isolated run-local configs and do not perform two-phase durable store mutations. |
| 2 | Restore, rollback and migration rewind state | not applicable | M2 harness driver checks O9 receipt/config/task state on fresh run roots; store restore is owned by kernel/Stream B/C. |
| 3 | Old binaries, old data, version fences | holds | Enforces `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, live `probe_installed_host_version`, and `DEFAULT_RECEIPT_MAX_AGE_S` TTL via `verify_review_host_receipt`. |
| 4 | Every path to the same invariant | fixed here | Both `build_native_o9_review_context` and `run_m2_rehearsal(mode="native")` enforce `resolve_independent_accepted_build_digests`, `DEFAULT_OBSERVER_CHANNEL_ID`, `ReviewReceiptKind.NATIVE`, non-synthetic labels, and `hooks=None`. |
| 5 | Concurrency, shutdown and cutoffs | holds | `live_m2_daemon(..., hooks=None)` uses bounded `ready_evt.wait(20s)` / `thr.join(10s)` and requires clean `[0]` daemon exit. |
| 6 | Authority, identity and scope | fixed here | Rejects missing/empty/unapproved `accepted_build_digests`, unregistered observer channels (`"unregistered-observer-99"`, `"observer.test.win32"`), and synthetic/fixture labels. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed on missing/symlinked receipt/allowlist files, future skew > 60s, age > `DEFAULT_RECEIPT_MAX_AGE_S`, missing probes, or `< 4` verified Layer-2 targets. |
| 8 | What actually left, and to whom | holds | All M2 receipt outputs pass through `sanitize_json`/`redact_text`; regenerated `fixture-m2-receipt.json` verified 0 secret/private-path leaks. |
| 9 | The world outside the daemon | holds | Pins resolved `claude.EXE`, `settings_file`, and `empty_mcp_file` SHA-256 digests in `AuthorizedProfileBinding` and probes live host binaries (`claude-code`, `codex`). |
| 10 | Evidence and oracles | fixed here | Positive native context twin + negative unregistered-observer, expired-TTL, unset-allowlist, and unapproved-build twins + fixture separation check all pass; `M1` self-auth `build_digest` mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | `fixture-m2-receipt.json` records `code_sha == a8fd12152adef8d3feca2c7afb4c49ac1f3fc704`, `receipt_kind="fixture"`, `receipt_kind_for_gate="fixture"`, and `live_layer2_verified=false`. |

---

## Finding `F17` · Strict Criterion 5 Killed-Session Evaluator (§15 & §19)

### 1. Invariant
An M2 Criterion 5 killed-session acceptance check must accept only a durable draft/patch committed for the killed session's exact task (matching `branch_taken`/`window_status` and linked `skill_revisions`/`episodes` rows) or an MCP-delivered `skill_review_pending` fallback bound to that exact task, session, source window digest, and reason, failing closed on `succeeded_no_candidate`, empty/synthetic native session IDs, unlinked/discarded runs, and fixture capture in native mode.

### 2. Sibling Sweep
- `scripts/rehearse_m2.py:_execute_killed_session_review`: previously accepted `succeeded_no_candidate`, skipped `skill_revisions`/`episodes` verification, and checked only `"skill_review_pending" in degraded_codes`. Fixed to fail closed on `succeeded_no_candidate`/discarded/`served_only`, verify `skill_revisions` + `episodes` linkage for `succeeded_draft`/`succeeded_patch`, verify `skill_review_pending` SQLite row + MCP `prepare_task` `skill_review` seam (`task_id`, `session_ref`, `source_window_digest`, `reason`), derive `source_window_digest` directly from SQLite `skill_review_pending` (never copying from `fallback_seam`), and record `session_ref`, `session_wire_id`, `source_window_digest`, `verified_revision_linked`, and `verified_episode_linked` in `kill_result`.
- `scripts/rehearse_m2.py:evaluate_m2_criterion5_result`: enforces exact `(branch_taken, window_status)` pairing (`post_session_review_draft` <-> `succeeded_draft`, `post_session_review_patch` <-> `succeeded_patch`), non-empty `raw_session_id` (and matching `claude_session_id` + non-`RAW-M2-KILL-` + `live_killed_host_stream_bound_by_driver` in native mode), `verified_revision_linked` + `verified_episode_linked`, and unconditional pending-fallback `session_ref`/`session_wire_id`/`source_window_digest` binding (`session_ref_wire_id(session_ref) == session_wire_id == seam.session_ref` and `seam.source_window_digest == source_window_digest`).
- `scripts/rehearse_m2.py:_run_fixture_pending_fallback_control`: strengthened to verify `pdata["skill_review"]["task_id"] == tid2` on the fallback MCP response.
- `src/superbrain/application/_skill_review_finish.py` & `src/superbrain/storage/_skill_review_commit.py`: checked (untouched); `succeeded_no_candidate` remains a valid §19 runtime outcome while M2 Criterion 5 fails closed on it.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Verifies both `skill_review_windows` terminal state AND corresponding `skill_revisions` + `episodes` rows (or `skill_review_pending` + MCP `skill_review` seam). |
| 2 | Restore, rollback and migration rewind state | not applicable | Criterion 5 runs on a single rehearsal store without restore; epoch/revision linkage is checked via `(skill_id, revision_epoch, revision, digest)`. |
| 3 | Old binaries, old data, version fences | not applicable | Rehearsal driver exercises current store v14 / policy v11 and MCP v2 `SCHEMA_VERSION`. |
| 4 | Every path to the same invariant | fixed here | `_execute_killed_session_review`, `evaluate_m2_criterion5_result`, and `_run_fixture_pending_fallback_control` all enforce exact task/session/window binding. |
| 5 | Concurrency, shutdown and cutoffs | holds | Daemon review worker polling is deadline-bounded (`90s` native / `15s` fixture) and stops cleanly via `live_m2_daemon` context exit. |
| 6 | Authority, identity and scope | fixed here | Rejects empty `raw_session_id`, `RAW-M2-KILL-*`, or `fixture_driver_seeded_session` in native mode, and verifies `repo_key == ws_x.repo_id` and `principal_id == 'system:worker:skill-review'`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed on `succeeded_no_candidate`, swapped draft/patch labels, `served_only`, `discarded`, `parse_error`, or `cancelled` without matching `skill_review_pending` row/seam. |
| 8 | What actually left, and to whom | holds | Inspects `skill_review_pending` and MCP `prepare_task` `skill_review` seam without leaking raw tokens or private paths. |
| 9 | The world outside the daemon | holds | Native mid-task kill enforces `killed_while_alive=True`, `saw_prepare_before_kill=True`, and non-empty live `claude_session_id == raw_session_id`. |
| 10 | Evidence and oracles | fixed here | Positive draft twin passes; `succeeded_no_candidate` and `{"bad": "shape"}` negative twins fail (`passed=False`); adjacent edge checks and `M2` `succeeded_no_candidate` mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | Runtime §19 `succeeded_no_candidate` stays untouched in `src/`; M2 Criterion 5 gate matches §15/§19 and `test_sp4_remed_d_m2.py`. |

---

## Finding `F18` · Full-Tuple ReadAck Verifier & Claim vs Observed Separation on X & Y

### 1. Invariant
Every M2 delivery-and-acknowledgment gate must verify the complete correlated tuple `(Delivery, ServedReceipt, ReadAck, task_id, principal_id, full SkillRef, authoritative resource manifest, UsageRecord, outcome_id, and every applied_ref)` across every rehearsal workspace and keep agent claims strictly disjoint from independently observed check outcomes.

### 2. Sibling Sweep
- `scripts/rehearse_m2.py:_query_delivery_and_ack`: projects each durable store table strictly from its own columns without copying `skill_usage` fields into `read_ack`: `delivery` (`skill_deliveries`), `served` (`artifact_send_attempt`), `read_ack` (`artifact_read_ack` only), `ack_event` (`skill_usage_events` where `level='read_ack'`), `applied_events` (all `skill_usage_events` where `level='declared_applied'`, `ORDER BY recorded_at ASC`), `usage` (`skill_usage`), and `outcome_record` (`skill_submission_outcomes` by `episode_id = 'outcome:' || outcome_id`).
- `scripts/rehearse_m2.py:verify_m2_read_ack`: cross-verifies every independent projection (`delivery`, `served`, `read_ack`, `ack_event`, `applied_events`, `usage`, `outcome_record`) and mandatory `expected_resource_digests` (`_query_expected_skill_resources`, failing closed when `None`/empty or `"SKILL.md"` missing), checking `ack_event.detail.ack_id == read_ack.ack_id`, `ack_event.detail.outcome_id == usage.outcome_id == applied_events[i].detail.outcome_id == outcome_record.payload.outcome_id`, `outcome_record.payload.status in ('declared', 'observed')`, and `applied_events[i].served_receipt_id in (None, served_receipt_id)`.
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`step1b_summary` for X & `levels_y` for Y): enforces `verify_m2_read_ack` on BOTH Repo X (`bx_ev`) and Repo Y (`by_ev`) before `passed=True`, preserves `levels_y["3_read_ack"]["usage_level"]` from `usage.level`, and separates `claimed_applied` (`_extract_applied_refs` / `agent_messages`, zero `check_*_passed` keys) from `observed_behavior` (`check_*_passed` / `stdout` / `state_sha256`, zero `applied_refs` keys) on both X and Y.
- `scripts/rehearse_m2.py` Criterion 2 (`2_disconnect_after_serve`) & Criterion 3 (`3_local_file_same_digest_control`): checked; Criterion 2 asserts `read_ack is None` (`valid_read_ack=False`) and Criterion 3 asserts `counts_after == counts_before`.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Distinguishes `served_only` (Criterion 2, `read_ack is None`) from acknowledged delivery (`ack_id != served_receipt_id`, `usage` recorded with `local_file_excluded == 0`). |
| 2 | Restore, rollback and migration rewind state | fixed here | Verifies strict `type(x) is int` `revision_epoch` AND `revision` equality across `SkillRef`, `artifact_send_attempt`, `artifact_read_ack`, and `skill_usage`. |
| 3 | Old binaries, old data, version fences | fixed here | Preserves `revision_epoch` in serialized `served` blocks of `fixture-m2-receipt.json` (`x_served_epoch=0`, `y_served_epoch=0`). |
| 4 | Every path to the same invariant | fixed here | Both Repo X (`step1b`) and Repo Y (`step1e`) in both `--mode fixture` and `--mode native` execute the single shared `verify_m2_read_ack` helper across all `applied_refs`. |
| 5 | Concurrency, shutdown and cutoffs | holds | SQLite queries use `contextlib.closing(sqlite3.connect(store_db))` after MCP tool completion; no locks held across I/O. |
| 6 | Authority, identity and scope | fixed here | Verifies `principal_id`, `task_id`, `delivery_id`, `repo_id`, `skill_id`, and `outcome_id` match across `skill_deliveries`, `artifact_send_attempt`, `artifact_read_ack`, `skill_usage`, and every `applied_refs` item. |
| 7 | Fail closed at limits and on the unknown | fixed here | Rejects `None` sections, missing `expected_resource_digests`, empty/duplicate/malformed `resource_digests`, `bool` passed as `int`, or any single-field mismatch via `overall_passed`. |
| 8 | What actually left, and to whom | fixed here | Strictly isolates `4_claimed_applied` / `claimed_applied` (agent claims) from `5_observed_behavior` / `observed_behavior` (independent `check_x.py`/`check_y.py` execution), with 0 private paths in fix notes/receipts. |
| 9 | The world outside the daemon | holds | Independent subprocess `check_x.py` / `check_y.py` reads `state.json` on disk rather than trusting MCP `record_outcome` claims. |
| 10 | Evidence and oracles | fixed here | Positive control + all 10 single-field X/Y corruption twins pass in `test_sp4_remed_d_m2.py`; adjacent edge checks pass; `M3` `usage.revision_epoch` mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | `fixture-m2-receipt.json` (`code_sha=a8fd12152adef8d3feca2c7afb4c49ac1f3fc704`) records `read_ack_verified: {"repo_x": true, "repo_y": true}` with independent `read_ack`, `ack_event`, `ack_events` (`len == 1`), `applied_events`, `usage`, and `outcome_record` projections and sanitized audit evidence inside `observed_behavior` on X and Y. |

---

## Fix Note for Stage-2 `#606` Remediation (`10339c52..61e578d5`)

1. **Invariant:** Native build authorization must require an independent allowlist, Criterion 5 must enforce exact task/session/window/outcome pairing, ReadAck validation must bind every mandatory resource and applied ref, and published receipts/notes must match the verified `CODE_SHA` without leaking local paths.
2. **Sibling Sweep:** Audited `scripts/_m2_helpers.py` (`resolve_independent_accepted_build_digests`, `build_native_o9_review_context`), `scripts/rehearse_m2.py` (`_query_delivery_and_ack`, `verify_m2_read_ack`, `_make_fixture_driver_o9_receipt`, `_make_fixture_draft_sim_hooks`, `evaluate_m2_criterion5_result`, `_execute_killed_session_review`, `run_m2_rehearsal`), `docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`, and `docs/notes/2026-12-11-sp4-remed-stream-d.md`.
3. **Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | fixed here | `evaluate_m2_criterion5_result` now requires `verified_revision_linked` and `verified_episode_linked` alongside `review_job_id` and exact `(branch_taken, window_status)` pairing. |
| 2 | Restore, rollback and migration rewind state | holds | `verify_m2_read_ack` preserves `revision_epoch` + `revision` checks across `served`, `read_ack`, `usage`, and `SkillRef`. |
| 3 | Old binaries, old data, version fences | fixed here | Verified `served.revision_epoch == 0` is present in `fixture-m2-receipt.json` for both Repo X and Repo Y, and `code_sha` matches `CODE_SHA` `61e578d5480a1a6ac1aeec95ab912a9f88c48306`. |
| 4 | Every path to the same invariant | fixed here | `_query_delivery_and_ack` fetches all `declared_applied` events; `verify_m2_read_ack` iterates every `applied_refs` entry and requires non-empty `expected_resource_digests`. |
| 5 | Concurrency, shutdown and cutoffs | holds | No changes to daemon startup/shutdown locking or timeouts. |
| 6 | Authority, identity and scope | fixed here | Removed `{rcpt.build_digest}` self-authorization; requires `accepted_build_digests` arg, `SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS`, or `review_accepted_build_digests.json`; checks `seam.session_ref`/`source_window_digest`/`reason` and `ack.outcome_id == usage.outcome_id`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed on missing/empty allowlist, `expected_resource_digests is None`, empty `raw_session_id`, swapped draft/patch labels, and `< 4` Layer-2 checks (`live_layer2_verified=false` in fixture mode). |
| 8 | What actually left, and to whom | fixed here | Scrubbed all absolute local user-home paths from this fix note; leak scan verified `0` secret/private-path leaks across both `fixture-m2-receipt.json` and this file. |
| 9 | The world outside the daemon | holds | Isolated fixture-only `_FixtureReviewRunner` hooks inside `_make_fixture_draft_sim_hooks` (`assert not is_native`) and defaulted `_make_fixture_driver_o9_receipt` to `ReviewReceiptKind.FIXTURE`. |
| 10 | Evidence and oracles | fixed here | Re-ran full static checks, dual-Python `19 passed` on `61e578d5`, adjacent edge checks, and `3/3` isolated behavioral mutant kills (including `M1` self-auth `build_digest`). |
| 11 | The document agrees with itself | fixed here | Reconciled `fixture-m2-receipt.json` (`code_sha=61e578d5480a1a6ac1aeec95ab912a9f88c48306`), v7 seal receipts, and all lens table entries consistently. |

---

## Fix Note for Stage-2 `#625` Remediation (Round 3 · `CODE_SHA` `18b523362f5b09f51c7341aef887bebf430a7e54`)

1. **Invariant:** Verifiers must never synthesize, copy, or selectively optionalize the fields they cross-check against authoritative store rows or MCP seams; pending-fallback Criterion 5 must unconditionally bind `(session_ref, session_wire_id, source_window_digest)` from DB-independent provenance, and ReadAck verification must independently project and cross-check every underlying table (`artifact_read_ack`, `skill_usage_events`, `skill_usage`, `skill_submission_outcomes`).
2. **Sibling Sweep:** Audited `scripts/rehearse_m2.py` (`evaluate_m2_criterion5_result`, `_execute_killed_session_review`, `_query_delivery_and_ack`, `_extract_applied_refs`, `verify_m2_read_ack`, `run_m2_rehearsal` Repo X/Y summary builders) plus `_run_fixture_pending_fallback_control` (`already binds session_ref/session_wire_id/source_window_digest cleanly`) and `src/superbrain/storage/_skill_usage_store.py` (confirmed `level='declared_applied'` `skill_usage_events` rows persist `served_receipt_id=None` while `level='read_ack'` and `skill_usage` persist `served_receipt_id`).
3. **Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | fixed here | `_query_delivery_and_ack` and `verify_m2_read_ack` now independently detect a crash/omission across any of `artifact_read_ack`, `skill_usage_events` (`read_ack` and `declared_applied`), `skill_usage`, or `skill_submission_outcomes` (`missing_ack_event`, `ack_applied_events_missing`, `missing_outcome_record`). |
| 2 | Restore, rollback and migration rewind state | holds | Verifies `revision_epoch` and `revision` independently on `served`, `read_ack`, `ack_event`, every `applied_events` item, and `usage`. |
| 3 | Old binaries, old data, version fences | holds | `levels_y["3_read_ack"]["usage_level"]` stays populated directly from `usage.level` (without polluting `read_ack`) so existing `test_sp4_m2_rehearsal.py` contracts remain compatible alongside `ack_event` and `outcome_record`. |
| 4 | Every path to the same invariant | fixed here | Both Repo X (`step1b_summary`) and Repo Y (`levels_y`) in both fixture and native paths share `_query_delivery_and_ack`, `_extract_applied_refs`, and `verify_m2_read_ack`; pending Criterion 5 enforces unconditional `session_ref` and DB-derived `source_window_digest`. |
| 5 | Concurrency, shutdown and cutoffs | holds | `skill_usage_events` queries filter deterministically by `(delivery_id, skill_id, level)` (`ORDER BY recorded_at ASC`) under `contextlib.closing(sqlite3.connect(store_db))`. |
| 6 | Authority, identity and scope | fixed here | `evaluate_m2_criterion5_result` rejects missing/empty/whitespace `session_ref` or mismatched `session_ref_wire_id(session_ref)` in `skill_review_pending_fallback`; `verify_m2_read_ack` validates `principal_id`, `repo_id`, `delivery_id`, `task_id`, `ack_id`, and `outcome_id` independently on `ack_event`, `applied_events`, `usage`, and `outcome_record`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Rejects `None`/empty `session_ref`, `None`/`""` `source_window_digest`, missing `ack_event`, empty `applied_events`, foreign `served_receipt_id` on `applied_events` (allowing only `None` or exact `served_receipt_id`), and missing/corrupt `outcome_record`. |
| 8 | What actually left, and to whom | holds | Separates `claimed_applied` (`_extract_applied_refs`) from `observed_behavior` cleanly with zero `read_ack` cross-pollution and zero secret/private-path leaks. |
| 9 | The world outside the daemon | fixed here | `_execute_killed_session_review` sets `kill_result["source_window_digest"]` directly from SQLite `skill_review_pending` rather than copying `fallback_seam["source_window_digest"]`, keeping MCP seam output and DB state genuinely independent. |
| 10 | Evidence and oracles | fixed here | Re-verified on `CODE_SHA` `18b523362f5b09f51c7341aef887bebf430a7e54`: `5/5` isolated behavioral mutants killed (`rc=1`, including `M3` empty `session_ref` bypass and `M4` `outcome_record` skip), dual-Python `19 passed`, and regenerated `fixture-m2-receipt.json` (`passed=true`). |
| 11 | The document agrees with itself | fixed here | Updated `CODE_SHA`, sibling sweeps, and Round-3 verification receipts so fix notes and `fixture-m2-receipt.json` agree verbatim (`18b523362f5b09f51c7341aef887bebf430a7e54`). |

---

## Fix Note for Stage-2 `#646` Remediation (Round 4 · `CODE_SHA` `072a7d68edb659a5da9adf62e714f5e5ca71b77b`)

1. **Invariant:** Delivery/outcome verification must bind authoritative owner identity across every outcome-bearing store row, reject conflicting or ambiguous acknowledgment events by fetching all matching rows without truncation, and retain sanitized independently sourced correlation/audit records directly in receipt `observed_behavior` and `fixture_alternate_review_branch`.
2. **Sibling Sweep:** Audited `scripts/rehearse_m2.py` (`_query_delivery_and_ack`, `verify_m2_read_ack`, `run_m2_rehearsal` Repo X `step1b_summary` & Repo Y `levels_y`, `_run_fixture_pending_fallback_control`) plus `_execute_killed_session_review` (`already verifies prow[0] == expected_session_ref and db_window_digest == seam['source_window_digest']`) and `_query_delivery_and_ack` `applied_events` (`already omits LIMIT 1`).
3. **Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | `_query_delivery_and_ack` still independently queries `delivery`, `served`, `read_ack`, `ack_events`, `applied_events`, `usage`, and `outcome_record`, failing closed if any durable step is absent. |
| 2 | Restore, rollback and migration rewind state | holds | `verify_m2_read_ack` preserves independent `revision_epoch` and `revision` checks across `served`, `read_ack`, `ack_events`, `applied_events`, and `usage`. |
| 3 | Old binaries, old data, version fences | holds | `expected_owner_id: str | None = None` defaults to `None` for sealed caller compatibility while unconditionally validating `usage.owner_id` and `outcome_record.owner_id` parity; `run_m2_rehearsal` passes `expected_owner_id="dan"`. |
| 4 | Every path to the same invariant | fixed here | Both Repo X and Repo Y in both `--mode fixture` and `--mode native` pass `expected_owner_id="dan"`, inspect all `read_ack` `skill_usage_events` rows (`ack_events`, no `LIMIT 1`), and retain `ack_event`/`applied_events`/`outcome_record` in `observed_behavior`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Removed `LIMIT 1` from `skill_usage_events` (`level='read_ack'`) query so valid-then-conflicting and conflicting-then-valid rows are deterministically returned and rejected (`conflicting_ack_events_N`). |
| 6 | Authority, identity and scope | fixed here | Enforces non-empty `usage.owner_id` and `outcome_record.owner_id`, checks `outcome_record.owner_id == usage.owner_id`, and checks both against `expected_owner_id` when supplied. |
| 7 | Fail closed at limits and on the unknown | fixed here | Rejects `ack_events` count `!= 1` (`missing_ack_event` / `conflicting_ack_events_N`), missing/mismatched `owner_id`, and missing/mismatched DB-to-MCP `session_wire_id`/`source_window_digest` in `_run_fixture_pending_fallback_control`. |
| 8 | What actually left, and to whom | fixed here | `observed_behavior` on X and Y retains sanitized `ack_event`, `applied_events` (envelopes + IDs/epoch/digest/`served_receipt_id`), and `outcome_record`, while `claimed_applied` stays strictly isolated to agent `applied_refs`/`agent_messages`. |
| 9 | The world outside the daemon | fixed here | `_run_fixture_pending_fallback_control` polls SQLite `skill_review_pending` for `tid2` and cross-checks its `session_ref`/`session_wire_id`/`source_window_digest`/`reason` directly against the live MCP `prepare_task` `skill_review` seam. |
| 10 | Evidence and oracles | fixed here | Direct `#646` SQLite conflicting-row & `owner_id` checks (`CODEX_646_EDGE_CHECKS_OK`), `6/6` killed behavioral mutants (`M4` `outcome_record.owner_id` skip, `M5` `LIMIT 1` mask), dual-Python `19 passed`, and regenerated `fixture-m2-receipt.json` (`passed=true`) all pass on `072a7d68`. |
| 11 | The document agrees with itself | fixed here | Reconciled header `CODE_SHA`, v8 seal `8149d27d`, `F18` lens 11, and Round-4 verification summary with `fixture-m2-receipt.json` (`code_sha="072a7d68edb659a5da9adf62e714f5e5ca71b77b"`). |

---

## Fix Note for Stage-2 `#656` Remediation (Round 5 · `CODE_SHA` `0e273dd6ceef509f5e6aa21c81c7084a6c8374b3`)

1. **Invariant:** An acknowledgment gate must fail closed unless authoritative `ack_events` list cardinality is verified equal to `1` without wrapping a bare `ack_event` singleton, and serialized receipt documentation/audit checks must explicitly align DB `session_ref` (`sha256:<hex>`) with its deterministic wire representation (`session_ref_wire_id(session_ref)` = `sha256-<hex>`) matching the MCP `skill_review_seam.session_ref` byte-for-byte.
2. **Sibling Sweep:** Audited `scripts/rehearse_m2.py` (`verify_m2_read_ack`, `_query_delivery_and_ack`, `_run_fixture_pending_fallback_control`, `_execute_killed_session_review`) and regenerated `docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`. Verified directly on `fixture-m2-receipt.json` that `fixture_alternate_review_branch.session_wire_id` (`sha256-d753b68f9dde3fb046f023fbfcc8d605f6337f04967bbb3ec1d967cb0c71cfd6`) equals `fixture_alternate_review_branch.skill_review_seam.session_ref` byte-for-byte (`== session_ref_wire_id(session_ref)`), matching the exact same `session_ref` (`sha256:<hex>`) vs `session_wire_id` (`sha256-<hex>`) convention used in `5_killed_session_post_session_review`.
3. **Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | `_query_delivery_and_ack` still projects all durable store tables independently (`ack_events` list directly from `skill_usage_events`), and `verify_m2_read_ack` fails closed on missing or partial `read_ack` rows. |
| 2 | Restore, rollback and migration rewind state | holds | `verify_m2_read_ack` preserves independent `revision_epoch` and `revision` checks across `served`, `read_ack`, `ack_events[0]`, `applied_events`, and `usage`. |
| 3 | Old binaries, old data, version fences | fixed here | Removed the backward-compat bare-`ack_event` singleton fallback in `verify_m2_read_ack` because `_query_delivery_and_ack` always returns `ack_events: list[...]` and wrapping omitted/None `ack_events` masked cardinality proofs. |
| 4 | Every path to the same invariant | fixed here | Direct and query-driven callers of `verify_m2_read_ack` go through one unconditional `isinstance(raw_ack_evs, list) and len(raw_ack_evs) == 1` gate. |
| 5 | Concurrency, shutdown and cutoffs | holds | `verify_m2_read_ack` rejects duplicate (`len == 2`, identical or conflicting) `ack_events` rows from concurrent/retried writes via `len(ack_evs_list) != 1`. |
| 6 | Authority, identity and scope | holds | Preserves `usage.owner_id`, `outcome_record.owner_id`, `expected_owner_id`, `principal_id`, `repo_id`, and `task_id` checks across every row. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed on omitted `"ack_events"`, `ack_events=None`, non-list `ack_events`, empty `[]`, duplicate identical rows `[row, row]`, and conflicting multi-row lists (`ack_events_missing_or_invalid` / `missing_ack_event` / `conflicting_ack_events_N`). |
| 8 | What actually left, and to whom | holds | Retained sanitized `ack_event`/`applied_events`/`outcome_record` in `observed_behavior` on X/Y and full DB+MCP `skill_review_seam` binding in `fixture_alternate_review_branch`, with 0 secret/private-path leaks. |
| 9 | The world outside the daemon | holds | Verified live SQLite `skill_review_pending` `session_ref` (`sha256:...`) maps deterministically via `session_ref_wire_id` to `session_wire_id` (`sha256-...`) matching MCP `prepare_task` `skill_review_seam.session_ref` (`sha256-...`) byte-for-byte. |
| 10 | Evidence and oracles | fixed here | Verified `CODEX_656_EDGE_OK` (omitted/`None`/`[]`/duplicate `ack_events`), dual-Python `19 passed`, `7/7` killed mutants (`M6` singleton-fallback mutant `rc=1`), and receipt replay parity check on `0e273dd6`. |
| 11 | The document agrees with itself | fixed here | Documented `session_ref` (`sha256:...`) vs `session_wire_id == skill_review_seam.session_ref` (`sha256-...`) representation unambiguously and updated `CODE_SHA` + Round-5 receipts (`0e273dd6ceef509f5e6aa21c81c7084a6c8374b3`). |

---

## Fix Note for Stage-2 `#661` Remediation (Round 6 · `CODE_SHA` `a8fd12152adef8d3feca2c7afb4c49ac1f3fc704`)

1. **Invariant:** Serialized M2 receipt evidence must retain the full multi-row `ack_events` collection claimed by the fix note inside both `observed_behavior` blocks (`X` and `Y`) so `len(ack_events) == 1` cardinality and `ack_events == [ack_event]` parity are directly auditable from the saved receipt artifact.
2. **Sibling Sweep:** Audited all four `step1b_summary` (Repo X, native and fixture) and `levels_y` (Repo Y, native and fixture) builders in `scripts/rehearse_m2.py` plus regenerated `docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`. Added `"ack_events"` alongside `"ack_event"`, `"applied_events"`, and `"outcome_record"` in `step1b_summary` + `step1b_summary["observed_behavior"]` and in `levels_y["3_read_ack"]` + `levels_y["5_observed_behavior"]` uniformly across native and fixture modes.
3. **Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | `_query_delivery_and_ack` still projects all durable store tables independently (`ack_events` list directly from `skill_usage_events`), and missing rows surface in serialized `ack_events` (`[]`). |
| 2 | Restore, rollback and migration rewind state | holds | Serialized `ack_events[0]` preserves independent `revision_epoch` and `revision` fields on both Repo X and Repo Y. |
| 3 | Old binaries, old data, version fences | holds | Preserves existing `ack_event`, `usage_level`, `applied_events`, `usage`, and `outcome_record` keys alongside `ack_events` cleanly. |
| 4 | Every path to the same invariant | fixed here | All four summary paths (`X` native, `X` fixture, `Y` native, `Y` fixture) serialize `ack_events` in both the delivery/ack section and `observed_behavior` (`5_observed_behavior`). |
| 5 | Concurrency, shutdown and cutoffs | holds | `ack_events` list is ordered `ORDER BY recorded_at ASC` and retains all rows so concurrent duplicates would be immediately visible in the receipt. |
| 6 | Authority, identity and scope | holds | Preserves `delivery_id`, `principal_id`, `repo_id`, `skill_id`, and `served_receipt_id` inside every serialized `ack_events` entry. |
| 7 | Fail closed at limits and on the unknown | holds | `verify_m2_read_ack` continues to require `isinstance(ack_events, list) and len(ack_events) == 1` before `passed=true`. |
| 8 | What actually left, and to whom | fixed here | Retained sanitized `ack_events` in `observed_behavior` on X and Y with zero secret/private-path leaks (`claimed_applied` stays isolated to agent `applied_refs`). |
| 9 | The world outside the daemon | holds | `fixture-m2-receipt.json` is emitted through `sanitize_json` with real store `ack_events` rows recorded after `McpStdioClient` round-trips. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `a8fd1215`: `ack_events` present with `len == 1` and `== [ack_event]` in both X and Y `observed_behavior`, dual-Python `19 passed`, and `7/7` killed mutants. |
| 11 | The document agrees with itself | fixed here | `fixture-m2-receipt.json` now contains `ack_events` matching `F18` and `#656`/`#661` fix notes verbatim (`code_sha="a8fd12152adef8d3feca2c7afb4c49ac1f3fc704"`). |

---

## Verification Summary (`CODE_SHA` `a8fd12152adef8d3feca2c7afb4c49ac1f3fc704`, Unified v8 Seal)

- **Test Seal (`v8`):** `test_lock.py check` on `8149d27d888a380d597fab56b0906d46ae092ec2` (`sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, `310` files) -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/rehearse_m2.py scripts/_m2_helpers.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent scripts/rehearse_m2.py scripts/_m2_helpers.py` -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Contracts: 2 kept, 0 broken.` (`361` files, `2582` dependencies, `rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 184.89s (0:03:04)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 140.83s (0:02:20)`** (`rc=0`)
- **Fixture Receipt Regeneration (`CODE_SHA` `a8fd12152adef8d3feca2c7afb4c49ac1f3fc704`):** `scripts/rehearse_m2.py --mode fixture --output docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json` -> `code_sha="a8fd12152adef8d3feca2c7afb4c49ac1f3fc704"`, `passed=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `receipt_kind="fixture"`, `o9_review_profile.receipt_kind_for_gate="fixture"`, `live_layer2_verified=false`, `len(ack_events) == 1` (`ack_events == [ack_event]`) in both X and Y `observed_behavior`, `session_ref_wire_id(fixture_alternate_review_branch.session_ref) == fixture_alternate_review_branch.session_wire_id == fixture_alternate_review_branch.skill_review_seam.session_ref`, `0` secret/private-path leaks.
- **Isolated Single-Fault Behavioral Mutants (temp copy + `sys.modules` preload assertion, `7/7` killed `rc=1`):**
  - `M1` (`m1_f16_self_auth_build_digest` in `scripts/_m2_helpers.py`): **Killed (`rc=1`)** (`test_f16`).
  - `M2` (`m2_f17_accept_no_candidate` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (`test_f17`).
  - `M3` (`m3_f17_pending_session_ref_bypass` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (empty `session_ref` on `skill_review_pending_fallback`).
  - `M4` (`m4_f18_skip_outcome_owner_id` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (foreign `outcome_record.owner_id`).
  - `M5` (`m5_f18_ack_events_limit1` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (conflicting second `read_ack` row masked by `LIMIT 1`).
  - `M6` (`m6_f18_ack_events_singleton_fallback` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (omitted `ack_events` fallback).
  - `M7` (`m7_f18_skip_usage_epoch` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (`test_f18`).

---

## Step 5 Addendum (`#728` — Criterion 5a Mid-Task Kill Driver & Idempotent MCP Retry, `CODE_SHA` `9e80c21a2f0dac5466c86a265043cc2ad0296a3c`)

### Finding Summary (`#728`)

During live Step 5 Windows native M2 execution on `sp4_review_promotion`, `run_claude_kill_mid_task` in `scripts/_m2_helpers.py` armed `saw_prepare` by substring matching `"mcp__superbrain__prepare_task" in line` and `'"tool_result"' in line`. Because Claude Code `stream-json` emits `"tools": [..., "mcp__superbrain__prepare_task", ...]` in line 1 (`type="system"`, `subtype="init"`), calling `Read` on `state.json` before `prepare_task` fired the mid-task kill prematurely on an unrelated `Read` `tool_result` with `prepare_task` never invoked. Separately, under Windows native load, idempotent `McpStdioClient.call_tool` invocations in `rehearse_m2.py` could receive transient `deadline_exceeded` followed immediately by `in_progress` while the loopback reservation remained active.

### 1. Invariant

A live mid-task kill signal must only fire after observing an authenticated, non-error JSON `tool_result` correlated by `tool_use_id` to an issued `prepare_task` `tool_use` with a positive payload identifier, and any automated retry of an IPC/MCP tool call must require a non-empty caller-supplied idempotency key and limit retries strictly to transient in-flight/deadline codes.

### 2. Sibling Sweep

- **All Claude/Codex host parsers & drivers (`scripts/_m2_helpers.py`):** Checked `run_claude_kill_mid_task`, `_parse_claude_stream_json`, `run_claude_mcp_task`, and `run_codex_mcp_task`. Extracted shared `_extract_claude_stream_event_fields`, `_iter_tool_result_payload_dicts`, `_is_valid_prepare_task_tool_result`, `ClaudePrepareKillTracker`, and `_build_claude_mcp_cmd` so `_parse_claude_stream_json` and `run_claude_kill_mid_task` decode `stream-json` identically; `run_codex_mcp_task` and `_parse_codex_jsonl` parse `item.completed` (`type="mcp_tool_call"`) directly without substring matching and turned out fine.
- **All Criterion 5a & fallback MCP callers (`scripts/rehearse_m2.py`):** Checked Criterion 5a prompt in `run_m2_rehearsal` (hardened to require `prepare_task` strictly before `Read` + wait) and `_execute_killed_session_review` (`assert p_fb["ok"] is True, p_fb` added so failed `prepare_task` raises immediately instead of proceeding to an unrelated `get_artifact` error). Checked `McpStdioClient.call_tool` retry gating across all `rehearse_m2.py` callers: retries (`0.5s, 1.0s, 2.0s, 4.0s`) trigger only when `idempotency_key` is a non-empty `str` and `error.code in {"deadline_exceeded", "in_progress"}`; non-idempotent calls (`backoffs_s = ()`) and non-transient error codes fail closed after attempt 1.
- **Daemon/src isolation:** Verified `src/` and `tests/` were not modified; `.verification/task9-seal.json` (`334` files) differs solely on `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py`, requiring `[reseal-authorized]` review sign-off.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | Mid-task kill executes only after `assert proc.poll() is None` following structured `tool_use_id` + `delivery_id` correlation; if `prepare_task` never succeeds, helper cleans up the process and raises structured diagnostics (`rc`, `events`, `tool_uses`, `tool_results`). |
| 2 | Restore, rollback and migration rewind state | not applicable | Harness driver (`_m2_helpers.py` / `rehearse_m2.py`) does not store persistent state or touch migrations/restore epochs (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_parse_claude_stream_json` preserves its exact return dictionary shape (`session_id`, `tool_uses`, `tool_results`, `final_result`); `ClaudePrepareKillTracker` uses schema-tolerant text/JSON extraction (`delivery_id` top-level or `data.delivery_id`). |
| 4 | Every path to the same invariant | fixed here | Unified `stream-json` line extraction in `_extract_claude_stream_event_fields` across both `_parse_claude_stream_json` and `ClaudePrepareKillTracker`; enforced strict `idempotency_key` + transient-code gating uniformly in `McpStdioClient.call_tool`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Widened `run_claude_kill_mid_task` bounded wait (`timeout_s=90.0`) and `run_claude_mcp_task` (`timeout_s=180.0`) while guaranteeing `proc.kill()` + `proc.wait(timeout=10)` on both success and failure/timeout exit paths. |
| 6 | Authority, identity and scope | holds | `_is_valid_prepare_task_tool_result` rejects `is_error=True`, `ok=False`, non-null `error`, missing `delivery_id`, or unlinked `tool_use_id`s; `McpStdioClient` refuses retries unless an explicit non-empty `idempotency_key` is present. |
| 7 | Fail closed at limits and on the unknown | fixed here | Unrecognized JSON lines, banner `"init"` tools, non-`prepare_task` tool calls (`Read`), and unparseable `tool_result` payloads return `False`; bounded retry exits fail-closed after 4 backoffs with original `parsed` error intact. |
| 8 | What actually left, and to whom | holds | Receipts retain only sanitized `pre_kill_tool_uses` and stream metadata (`captured_events_count`, `claude_session_id`, `task_id`); failure diagnostics record event counts and tool names/IDs without private local paths or secrets. |
| 9 | The world outside the daemon | fixed here | Accounted for real `claude.EXE` Windows stream buffering, tool-ordering variance (hardened Criterion 5a prompt), and transient daemon loopback deadline contention (`DEADLINE_EXCEEDED` -> `IN_PROGRESS`) under real subprocess load. |
| 10 | Evidence and oracles | fixed here | Verified against real live Windows native M2 dry-run (`passed=true`, `saw_prepare_before_kill=true`, `killed_while_alive=true`, `criterion5_verified=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`), dual-Python `19 passed`, synthetic stream-json + retry controls, and `3/3` killed behavioral mutants (`rc=1`). |
| 11 | The document agrees with itself | fixed here | Updated ledger notes match committed driver behavior at `CODE_SHA` `9e80c21a2f0dac5466c86a265043cc2ad0296a3c` verbatim (`skill_review_pending_fallback` branch semantics, timeouts, and seal status). |

### Verification Summary (`CODE_SHA` `9e80c21a2f0dac5466c86a265043cc2ad0296a3c`)

- **Test Seal (`v9` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Task 9 Seal Scope (`.verification/task9-seal.json`, `334` files):** Differs solely on Stream D-owned `scripts/_m2_helpers.py` (`sha256:458c9defcbe6f... -> sha256:cae79829b0dac...`) and `scripts/rehearse_m2.py` (`sha256:53bc4a03096d7... -> sha256:818ed99eb872c...`); `[reseal-authorized]` requested on review pass.
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Live Windows Native M2 Dry-Run (`rehearse_m2.py --mode native --owner-approved`, `CODE_SHA` `9e80c21a2f0dac5466c86a265043cc2ad0296a3c`):**
  - `passed=true`, `receipt_kind="native"`, `live_layer2_verified=true`, `used_default_daemon_config=true`
  - `read_ack_verified={"repo_x": true, "repo_y": true}`
  - `criterion5_verified=true`: `saw_prepare_before_kill=true`, `killed_while_alive=true`, `captured_events_count=11`, `pre_kill_tool_uses=[mcp__superbrain__prepare_task]`, `branch_taken="skill_review_pending_fallback"`, `window_status=null`, `0` secret/private-path leaks.
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 118.93s (0:01:58)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 118.44s (0:01:58)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`3/3` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: `ClaudePrepareKillTracker` fires solely at valid `prepare_task` `tool_result` (ignores `system/init` tools banner, `Read` `tool_result`, and `ok=False` `prepare_task` `tool_result`); `McpStdioClient.call_tool` retries transient `deadline_exceeded`/`in_progress` only when `idempotency_key` is non-empty.
  - `m_substring_init_plus_read`: **Killed (`rc=1`)**
  - `m_skip_delivery_id_ok_payload_check`: **Killed (`rc=1`)**
  - `m_retry_without_idempotency_key`: **Killed (`rc=1`)**

---

## Stage-2 Codex Remediation Addendum (`#731`, `CODE_SHA` `b6471949c6dc1c5b523bfc96174a04901aa5d63d`)

### Findings Summary (`#731`)

1. **`ClaudePrepareKillTracker.observe_line` ID collision (`scripts/_m2_helpers.py`):** `prepare_tool_use_ids` only added IDs and would remain armed if a `tool_use_id` were reused across `mcp__superbrain__prepare_task` and another tool such as `Read`.
2. **`run_claude_kill_mid_task` runtime liveness guard (`scripts/_m2_helpers.py`):** Used `assert proc.poll() is None`, which `python -O` strips, instead of an explicit runtime check routing premature process exit through the structured failure path.
3. **`_extract_claude_stream_event_fields` / `_parse_claude_stream_json` parity (`scripts/_m2_helpers.py`):** Filtered `tool_use` / `tool_result` extraction by `evt_type` in `_extract_claude_stream_event_fields`, narrowing events returned by `_parse_claude_stream_json` relative to pre-refactor callers.
4. **Failure diagnostic redaction (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`):** Emitted raw `p_fb` and raw `tool_results`/`tool_uses` lists on failure instead of sanitized allowlisted metadata.

### 1. Invariant

Kill-eligibility checks (`assistant` `tool_use` -> `user` non-error `tool_result`) must enforce unambiguous `tool_use_id -> tool_name` identity, runtime non-asserted liveness checks, and allowlisted/sanitized failure summaries without altering the event set parsed for existing callers.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:** Checked `_extract_claude_stream_event_fields`, `_parse_claude_stream_json`, `ClaudePrepareKillTracker`, `run_claude_kill_mid_task`, `run_claude_mcp_task`, and `_parse_codex_jsonl`. Updated `_extract_claude_stream_event_fields` to collect `tool_use`/`tool_result` blocks unconditionally across event types; updated `ClaudePrepareKillTracker` to track `tool_names_by_id` + `ambiguous_tool_use_ids` (disqualifying ID reuse in either collision order) and keep `evt_type == "assistant"` / `"user"` enforcement solely in `observe_line`. Replaced both `assert proc.stdout is not None` and `assert proc.poll() is None` with runtime checks (`proc.poll() is not None` breaks into the structured failure path without setting `saw_prepare=True`), and replaced raw `tool_uses`/`tool_results` failure text with `sanitize_json`-scrubbed allowlisted counts and `tool_names`. `_parse_codex_jsonl` and `run_claude_mcp_task` already inspect parsed tool results without `assert` liveness guards or unredacted payload dumps.
- **`scripts/rehearse_m2.py`:** Updated `_execute_killed_session_review` fallback guard (`if p_fb.get("ok") is not True:`) to emit `sanitize_json(p_fb.get("error") if "error" in p_fb else {"ok": p_fb.get("ok")}, [(repo_x, "<REPO_X>"), (data_root, "<DATA_ROOT>")])` via explicit `raise AssertionError(...)` (safe under `python -O`). Checked remaining `rehearse_m2.py` assertions in Criterion 5 (`lines 2123-2131`, `2261-2295`); none dump raw MCP secrets/paths beyond structural field mismatches.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | Runtime `if proc.poll() is not None: break` ensures an exited subprocess falls into the structured `if not saw_prepare:` cleanup path cleanly even under `python -O`. |
| 2 | Restore, rollback and migration rewind state | not applicable | Harness driver fix only; zero store migrations, snapshots, or `src/` files touched. |
| 3 | Old binaries, old data, version fences | fixed here | `_extract_claude_stream_event_fields` unconditionally emits `tool_use` and `tool_result` blocks across all event types, restoring full pre-refactor parity for `_parse_claude_stream_json` callers while keeping `ClaudePrepareKillTracker` strict on `"assistant"` / `"user"`. |
| 4 | Every path to the same invariant | fixed here | Both `prepare_task -> Read` and `Read -> prepare_task` ID reuse directions add the colliding `tool_use_id` to `ambiguous_tool_use_ids` in `ClaudePrepareKillTracker`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Eliminated `assert proc.poll() is None` and `assert proc.stdout is not None` so cutoff/exit races always execute deterministic process wait/kill cleanup under any optimization flags. |
| 6 | Authority, identity and scope | fixed here | `tool_use_id` now binds `tool_use_id -> tool_name` and permanently disqualifies ambiguous/reused/untyped IDs before allowing `saw_prepare = True`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Missing/non-string tool names on an ID mark that ID ambiguous; unparseable `tool_result` payloads or non-`assistant`/`user` events never arm kill (`False`). |
| 8 | What actually left, and to whom | fixed here | `run_claude_kill_mid_task` failure diagnostics emit only `rc`, `events`, `tool_use_count`, sanitized `tool_names`, `tool_result_count`, and `tool_result_error_count` (no raw `tool_use_id` or `tool_results` content); `rehearse_m2.py` fallback failure emits `sanitize_json(error)` rather than raw `p_fb`. |
| 9 | The world outside the daemon | holds | Runtime liveness checks (`proc.poll()`) and `sanitize_json` path replacements handle arbitrary host exits and workspace paths cleanly; live OpenRouter re-run currently hits external API credit exhaustion (`402`). |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `b6471949c6dc1c5b523bfc96174a04901aa5d63d`: `v9` seal `ok: true`, `ruff`/`mypy --strict`/`lint-imports` clean, synthetic controls covering both collision orders + non-assistant preservation + runtime exited-proc redaction + `4/4` killed mutants (`rc=1`), and dual-Python `19 passed`. |
| 11 | The document agrees with itself | fixed here | `#731` addendum updates Lens 3, 8, and 11 statements and records exact `CODE_SHA` `b6471949c6dc1c5b523bfc96174a04901aa5d63d` results and external OpenRouter `402` dry-run blocker honestly. |

### Verification Summary (`CODE_SHA` `b6471949c6dc1c5b523bfc96174a04901aa5d63d`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (verified before & after).
- **Task 9 Seal Scope (`.verification/task9-seal.json`, `334` files):** Differs solely on `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py` (exact current SHA-256 digests recorded in submission).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 118.29s (0:01:58)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 118.45s (0:01:58)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`4/4` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: verifies bi-directional `tool_use_id` collision rejection, non-`assistant` preservation in `_parse_claude_stream_json`, already-exited process failure routing + absence of raw `tool_use_id`/payload in diagnostic text, and `McpStdioClient` idempotent retry gating.
  - `m_substring_init_plus_read`: **Killed (`rc=1`)**
  - `m_skip_delivery_id_ok_payload_check`: **Killed (`rc=1`)**
  - `m_retry_without_idempotency_key`: **Killed (`rc=1`)**
  - `m_id_collision_allows_reuse`: **Killed (`rc=1`)**
- **Live Native `--mode native --owner-approved` Status at `b6471949`:**
  - **Blocked on external OpenRouter API credit limit (`402`):** `probe_o9_hosts.py` passed (`rcpt-sp4-o9-claude-openrouter-c3196174`), then `rehearse_m2.py` Criterion 1 failed with `API Error: 402 This request requires more credits, or fewer max_tokens. You requested up to 128000 tokens, but can only afford 123823`. Both `probe_o9_hosts.py` and `load_openrouter_settings_env` copy `CLAUDE_CODE_MAX_OUTPUT_TOKENS=524288` (`128000` requested) from user `~/.claude/settings.json`; a subsequent direct `claude.EXE` call with `CLAUDE_CODE_MAX_OUTPUT_TOKENS=4096` succeeded (`rc=0`), confirming the block is strictly remaining OpenRouter key credits `< 128000` (prior pre-`#731` live Windows dry-run at `9e80c21a` passed cleanly).

---

## Stage-2 Codex Remediation Round 2 Addendum (`#734`, `CODE_SHA` `930af9dd601a88fa5208bc5b06a5818cb8463b27`)

### Findings Summary (`#734`)

1. **`run_claude_kill_mid_task` kill outcome & cleanup (`scripts/_m2_helpers.py`):** `saw_prepare` and `killed_while_alive` were assigned before `proc.kill()`, and `proc.stdout is None` raised before terminating/reaping `proc`.
2. **Allowlisted failure diagnostics & fix-note function reference (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, `docs/notes/2026-12-11-sp4-remed-stream-d.md`):** `run_claude_kill_mid_task` serialized raw stream tool names rather than allowlisted tool names + `unknown_tool_count`; `_execute_killed_session_review` emitted `sanitize_json(p_fb)` payloads rather than `ErrorCode`-allowlisted error codes (`"invalid_response"` fallback); and `#731` notes named inner closure `_verify_pending_fallback_seam` instead of `_execute_killed_session_review`.

### 1. Invariant

Termination state (`saw_prepare`, `killed_while_alive`) must only transition after an actual live `proc.kill()` dispatch with guaranteed cleanup on every error path, and failure diagnostics must emit strictly allowlisted codes/tool names with counts for unrecognized values.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:** Added `_ALLOWED_CLAUDE_DIAG_TOOL_NAMES` (`{"Bash", "Read", "Edit", "Write", "mcp__superbrain__prepare_task", "mcp__superbrain__record_outcome", "mcp__superbrain__get_artifact"}`) and shared `_terminate_if_alive(proc)` helper (`poll() is not None` -> `False`; `try: proc.kill()` catching `ProcessLookupError` and `OSError` when `poll() is not None` -> `False`). Used `_terminate_if_alive` across all three exit points of `run_claude_kill_mid_task` (`proc.stdout is None`, post-`observe_line` kill setting `saw_prepare`/`killed_while_alive` strictly iff `_terminate_if_alive(proc)` returns `True`, and `if not saw_prepare:` fallback cleanup). Emits only allowlisted `tool_names` + `unknown_tool_count` on failure. Checked sibling `run_claude_mcp_task` and `run_codex_mcp_task`: both use bounded synchronous `subprocess.run(...)` (`proc.returncode`, `stderr_tail`) with no `kill`-liveness boolean or stream tool-name enumeration.
- **`scripts/rehearse_m2.py`:** Updated `_execute_killed_session_review` fallback guard (`if p_fb.get("ok") is not True:`) to allowlist `err_obj.get("code")` strictly against `{e.value for e in ErrorCode}` (falling back to static `"invalid_response"`) in `AssertionError(f"{label} prepare_task fallback probe failed: error_code={err_code}")`. Checked `#731` and `#728` sections in `docs/notes/2026-12-11-sp4-remed-stream-d.md` and replaced `_verify_pending_fallback_seam` with `_execute_killed_session_review`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | `_terminate_if_alive` prevents false `saw_prepare=True` / `killed_while_alive=True` when pre-kill `poll()` sees exit, `kill()` raises `ProcessLookupError` / exit-race `OSError`, or Win32/pre-set `proc.returncode` is populated (POSIX `send_signal` suppression with `returncode=None` is not claimed; see `#736`/`#738`). |
| 2 | Restore, rollback and migration rewind state | not applicable | Harness driver & docs fix only; no store migrations or snapshots (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` keep exact pre-refactor event extraction and schema. |
| 4 | Every path to the same invariant | fixed here | Shared `_terminate_if_alive` enforces uniform live-kill & cleanup across `proc.stdout is None`, mid-task kill, and timeout/failure exit paths. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | `proc.stdout is None` now terminates and waits (`timeout=10`) on `proc` before raising; pre-kill `poll()` exits, `ProcessLookupError` / exit-race `OSError`, and Win32/pre-set `proc.returncode` exits return `False` cleanly to structured failure (POSIX `send_signal` suppression leaving `returncode=None` is outside Win32 scope; see `#736`/`#738`). |
| 6 | Authority, identity and scope | holds | `ClaudePrepareKillTracker` continues strict bi-directional `tool_use_id -> tool_name` tracking with `ambiguous_tool_use_ids` disqualification. |
| 7 | Fail closed at limits and on the unknown | fixed here | Non-allowlisted stream tool names never appear in failure messages (`unknown_tool_count` only); non-`ErrorCode` / malformed fallback probe failures collapse to static `error_code="invalid_response"`. |
| 8 | What actually left, and to whom | fixed here | Failure diagnostics emit strictly allowlisted `_ALLOWED_CLAUDE_DIAG_TOOL_NAMES` + counts and `{e.value for e in ErrorCode}` codes (`"invalid_response"` fallback); zero raw stream strings or MCP payloads leave. |
| 9 | The world outside the daemon | fixed here | Explicitly handles POSIX `ProcessLookupError` and Windows `OSError` when a subprocess dies concurrently between `poll()` and `kill()`. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `930af9dd601a88fa5208bc5b06a5818cb8463b27`: `v9` seal `ok: true`, `ruff`/`mypy --strict`/`lint-imports` clean, synthetic controls (`RaceKillProc` exit race, `NoStdoutProc` cleanup, `RogueToolName_secret` redaction) + `6/6` killed mutants (`rc=1`), and dual-Python `19 passed`. |
| 11 | The document agrees with itself | fixed here | Corrected `_verify_pending_fallback_seam` references to `_execute_killed_session_review`, aligned Lens 8 to strict allowlisting, and kept exact `CODE_SHA` `930af9dd601a88fa5208bc5b06a5818cb8463b27` receipts. |

### Verification Summary (`CODE_SHA` `930af9dd601a88fa5208bc5b06a5818cb8463b27`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 146.81s (0:02:26)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 144.50s (0:02:24)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`6/6` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: tests bi-directional `tool_use_id` collisions, non-`assistant` event preservation, `RaceKillProc` (`poll()` -> `ProcessLookupError` on `kill()`), `NoStdoutProc` (`kill()`/`wait()` cleanup), unknown tool name redaction (`unknown_tool_count=1`), and `McpStdioClient` idempotent retry gating.
  - `m_substring_init_plus_read`: **Killed (`rc=1`)**
  - `m_skip_delivery_id_ok_payload_check`: **Killed (`rc=1`)**
  - `m_retry_without_idempotency_key`: **Killed (`rc=1`)**
  - `m_id_collision_allows_reuse`: **Killed (`rc=1`)**
  - `m_optimistic_saw_prepare_before_kill`: **Killed (`rc=1`)**
  - `m_unknown_tool_name_leaks`: **Killed (`rc=1`)**
- **Live Native `--mode native` Status:** Per `#733`, live `--mode native` remains pending Step 5.3 OpenRouter credit/token-cap resolution (prior full live native dry-run passed on `9e80c21a`).

---

## Stage-2 Codex Remediation Round 3 Addendum (`#736` & `#738`, `CODE_SHA` `98bf61b5bb130702743880a0b651423ff028928a`)

### Finding Summary (`#736` & `#738`)

`scripts/_m2_helpers.py::_terminate_if_alive` could return `True` on Windows (`win32`) if CPython's `Popen.kill()` (`_winapi.TerminateProcess`) caught `PermissionError` on an already-exited child, called `GetExitCodeProcess`, set `proc.returncode`, and returned `None` silently without raising. Conversely, on POSIX, `CPython Popen.send_signal()` calls `self.poll()` first and suppresses `ProcessLookupError` from `os.kill()` without setting `self.returncode`, so a post-`kill()` `proc.returncode is not None` check covers Windows `TerminateProcess` / pre-set `returncode` cases and does not claim cross-platform POSIX exit detection when `kill()` returns normally with `returncode is None` (`rehearse_m2.py` live native host execution targets Win32 `claude.EXE`).

### 1. Invariant

A kill-dispatch helper and its fix notes must state the exact platform scope proved: checking `proc.returncode is not None` immediately after `proc.kill()` rejects silent natural-exit detection when `Popen.kill()` populates `returncode` (as on Win32 `TerminateProcess` `PermissionError` -> `GetExitCodeProcess`), without claiming POSIX `send_signal` race detection when `proc.returncode` remains `None`.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py` (`_terminate_if_alive`, `run_claude_kill_mid_task`):** Added `if proc.returncode is not None: return False` immediately after `proc.kill()` inside `_terminate_if_alive(proc)`. Checked all sibling `.kill()` / `.terminate()` callers across `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py`: `McpStdioClient.kill_abruptly()` (`line 261`, Criterion 2 shim abrupt kill), `McpStdioClient.close()` (`line 273`, teardown fallback), `live_m2_daemon` (`line 1079-1080`, `stop_evt.set()` + `thr.join`), and `run_claude_mcp_task` / `run_codex_mcp_task` (`subprocess.run`) — none assert or emit a `killed_while_alive` claim.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | Live kill marks `saw_prepare=True` / `killed_while_alive=True` only when `_terminate_if_alive` returns `True` (pre-kill `poll() is None`, no exception, `proc.returncode is None`). |
| 2 | Restore, rollback and migration rewind state | not applicable | Subprocess kill helper & docs fix only; no persistent store, snapshot, or migration (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` remain unchanged and backward-compatible. |
| 4 | Every path to the same invariant | holds | `proc.stdout is None`, mid-task kill, and failure fallback cleanup share `_terminate_if_alive`; sibling `McpStdioClient.kill_abruptly`/`close` do not return `killed_while_alive` proofs. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Closes the Win32 `TerminateProcess` silent-exit race (`PermissionError` -> `GetExitCodeProcess` setting `proc.returncode`) by checking `proc.returncode is not None` immediately after `proc.kill()`; POSIX `send_signal` with `returncode=None` remains out of scope for this Win32 native harness. |
| 6 | Authority, identity and scope | holds | Unchanged bi-directional `tool_use_id -> tool_name` tracking in `ClaudePrepareKillTracker`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Whenever `Popen.kill()` populates `proc.returncode` (or raises `ProcessLookupError` / exit-race `OSError`), `_terminate_if_alive` returns `False` and `run_claude_kill_mid_task` fails closed via structured `RuntimeError`. |
| 8 | What actually left, and to whom | holds | Allowlisted `_ALLOWED_CLAUDE_DIAG_TOOL_NAMES` + counts and `ErrorCode` allowlist (`"invalid_response"` fallback) remain intact. |
| 9 | The world outside the daemon | fixed here | Accurately distinguishes Win32 `TerminateProcess` (`PermissionError` -> `GetExitCodeProcess` setting `proc.returncode`, covered by `proc.returncode is not None`) from POSIX `send_signal` (`ProcessLookupError` suppressed with `proc.returncode` remaining `None`, not claimed here; live native rehearsal runs on Win32). |
| 10 | Evidence and oracles | fixed here | Verified with negative (`SilentExitedKillProc` setting `returncode=0` inside `kill()`) and positive (`LiveKilledProc` keeping `returncode=None` until `wait()`) controls, plus `m_silent_kill_returncode_ignored` (`7/7` killed mutants `rc=1`) and dual-Python `19 passed` on Win32. |
| 11 | The document agrees with itself | fixed here | Updated `#736`/`#738` addendum to state the exact Win32 vs POSIX `Popen.kill()` boundary, full sibling `kill()` sweep, and `CODE_SHA` `98bf61b5bb130702743880a0b651423ff028928a` receipts. |

### Verification Summary (`CODE_SHA` `98bf61b5bb130702743880a0b651423ff028928a`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 119.05s (0:01:59)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 115.85s (0:01:55)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`7/7` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: verifies silent `Popen.kill()` exit (`SilentExitedKillProc`), positive live kill (`LiveKilledProc`), `ProcessLookupError` race, `NoStdoutProc` cleanup, ID collisions, unknown tool redaction, and `McpStdioClient` retry gating.
  - `m_substring_init_plus_read`, `m_skip_delivery_id_ok_payload_check`, `m_retry_without_idempotency_key`, `m_id_collision_allows_reuse`, `m_optimistic_saw_prepare_before_kill`, `m_unknown_tool_name_leaks`, `m_silent_kill_returncode_ignored`: **All `7/7` Killed (`rc=1`)**.
- **Live Native `--mode native` Status:** Pending Step 5.3 OpenRouter credit/token-cap resolution per `#733` (prior live dry-run passed on `9e80c21a`).

---

## Stage-2 Codex Remediation Round 4 Addendum (`#740`, `CODE_SHA` `2e1a4ba2d3e5758ed926568d6de0bce023aeef5e`)

### Findings Summary (`#740`)

1. **Doc/docstring cross-platform accuracy (`docs/notes/2026-12-11-sp4-remed-stream-d.md:360,364`, `scripts/_m2_helpers.py`):** Earlier `#734` Lens table rows (`360`, `364`) still overclaimed that exits between `poll()` and `kill()` always fail closed cross-platform, and `_terminate_if_alive`'s docstring (`"Kill proc only if alive; return True iff kill was dispatched before process exit."`) omitted the POSIX `send_signal` `ProcessLookupError`-suppression caveat.
2. **Sibling `kill_abruptly()` dispatch verification (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`):** `McpStdioClient.kill_abruptly()` returned `None`, and both Criterion 2 (`rehearse_m2.py:1700`) and Criterion 5 (`rehearse_m2.py:1860-1861`) called `kill_abruptly()` without verifying kill dispatch (Criterion 5 hardcoded `killed_mid_task=True`).

### 1. Invariant

Every rehearsal path that relies on abrupt process termination must inspect the verified boolean outcome of `_terminate_if_alive`, and every doc/docstring describing `_terminate_if_alive` must match the platform outcomes it can actually observe.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:** Generalized `_terminate_if_alive(proc: subprocess.Popen[Any]) -> bool` and updated its docstring to state explicitly (`"Dispatch kill iff proc appears alive; return False on pre-exit or Win32/preset returncode"` with comment detailing Win32 `TerminateProcess` vs POSIX `send_signal`). Updated `McpStdioClient.kill_abruptly()` to call `_terminate_if_alive(self._proc)`, reap with `wait(timeout=5)`, and return `bool` (`False` when `_proc is None` or already exited). Updated `McpStdioClient.close()` fallback kill path to reuse `_terminate_if_alive(self._proc)`.
- **`scripts/rehearse_m2.py`:** Updated Criterion 2 (`line 1700`: raises `RuntimeError` if `not mcp_d.kill_abruptly()`) and Criterion 5 fixture kill control (`lines 1860-1861`: captures `killed_abruptly = mcp_k.kill_abruptly()`, raises `RuntimeError` if `not killed_abruptly`, and sets `kill_meta = {"killed_mid_task": killed_abruptly, "saw_prepare_before_kill": True}`). Checked all `.kill()` / `.terminate()` occurrences across `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py` (`261`, `273`, `874`, `1700`, `1860`): zero remaining unguarded callers.
- **`docs/notes/2026-12-11-sp4-remed-stream-d.md`:** Narrowed earlier `#734` Lens 1 and Lens 5 rows (`360`, `364`) to align consistently with `#736`/`#738`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | Criterion 2 (`mcp_d.kill_abruptly()`) and Criterion 5 (`mcp_k.kill_abruptly()`) fail fast if the shim exited before abrupt kill dispatch instead of claiming `killed_mid_task=True`. |
| 2 | Restore, rollback and migration rewind state | not applicable | Harness kill helper & docs fix only; no persistent store, snapshot, or migration (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` remain unchanged. |
| 4 | Every path to the same invariant | fixed here | Unified `McpStdioClient.kill_abruptly`, `McpStdioClient.close`, and `run_claude_kill_mid_task` onto shared `_terminate_if_alive(proc: Popen[Any])`, and gated both Criterion 2 (`1700`) and Criterion 5 (`1860-1861`). |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Both `kill_abruptly()` and `close()` use `_terminate_if_alive` + bounded `wait(timeout=5)`, avoiding `Popen.kill()` exceptions or unverified termination claims. |
| 6 | Authority, identity and scope | holds | Unchanged bi-directional `tool_use_id -> tool_name` tracking in `ClaudePrepareKillTracker`. |
| 7 | Fail closed at limits and on the unknown | fixed here | `kill_abruptly()` returns `False` on `self._proc is None` or already-exited shim (Win32/`pre-set` `returncode` / `ProcessLookupError`; POSIX `send_signal` & `wait()` signal check closed in `#742` below); callers raise `RuntimeError` rather than silently succeeding or setting `killed_mid_task=True`. |
| 8 | What actually left, and to whom | holds | Allowlisted `_ALLOWED_CLAUDE_DIAG_TOOL_NAMES` + counts and `ErrorCode` allowlist remain intact. |
| 9 | The world outside the daemon | fixed here | Docstring and comment in `_terminate_if_alive` state Win32 `TerminateProcess` vs POSIX `send_signal` semantics explicitly without cross-platform overclaim. |
| 10 | Evidence and oracles | fixed here | Verified with negative (`ExitedShimProc` -> `kill_abruptly() is False`), positive (`LiveShimProc` -> `True` + `killed` + `waited`), `m_kill_abruptly_returns_true_unconditionally` (`8/8` killed mutants `rc=1`), and dual-Python `19 passed` exercising live fixture Criterion 2 & Criterion 5 `kill_abruptly()` paths. |
| 11 | The document agrees with itself | fixed here | Aligned lines `360` and `364` with `#736`/`#738` and recorded exact `CODE_SHA` `2e1a4ba2d3e5758ed926568d6de0bce023aeef5e` receipts. |

### Verification Summary (`CODE_SHA` `2e1a4ba2d3e5758ed926568d6de0bce023aeef5e`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 119.25s (0:01:59)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 117.42s (0:01:57)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`8/8` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: verifies `McpStdioClient.kill_abruptly()` negative/positive cases (`ExitedShimProc` / `LiveShimProc`), `SilentExitedKillProc`, `LiveKilledProc`, `ProcessLookupError` race, `NoStdoutProc` cleanup, ID collisions, unknown tool redaction, and `McpStdioClient` retry gating.
  - `m_substring_init_plus_read`, `m_skip_delivery_id_ok_payload_check`, `m_retry_without_idempotency_key`, `m_id_collision_allows_reuse`, `m_optimistic_saw_prepare_before_kill`, `m_unknown_tool_name_leaks`, `m_silent_kill_returncode_ignored`, `m_kill_abruptly_returns_true_unconditionally`: **All `8/8` Killed (`rc=1`)**.
- **Live Native `--mode native` Status:** Pending Step 5.3 OpenRouter credit/token-cap resolution per `#733` (prior live dry-run passed on `9e80c21a`).

---

## Stage-2 Codex Remediation Round 5 Addendum (`#742`, `CODE_SHA` `198e5251302b746dc2f978428ebb9c3bc16fbca5`)

### Findings Summary (`#742`)

1. **`kill_abruptly()` / `close()` `TimeoutExpired` suppression (`scripts/_m2_helpers.py:264,276`):** Both `kill_abruptly()` and `close()` suppressed `subprocess.TimeoutExpired` on `wait(timeout=5)` (and `close()` cleared `self._proc = None` afterward), risking false `killed_mid_task=True` / Criterion 2 verification while the process remained alive and preventing cleanup retries.
2. **POSIX `send_signal()` / zombie exit race (`scripts/_m2_helpers.py`, `docs/notes/2026-12-11-sp4-remed-stream-d.md`):** On POSIX (`os.name != "nt"`), `Popen.kill()` calls `Popen.send_signal()`, which suppresses `ProcessLookupError` without setting `returncode`, allowing natural exits between `poll()` and `kill()` to pass `_terminate_if_alive()` and `kill_abruptly()` unnoticed.

### 1. Invariant

Process-death verification must propagate reap timeouts without clearing process state, and abrupt termination must reject natural exits on both Win32 (`TerminateProcess` exit/return-code detection) and POSIX (`os.kill(..., SIGKILL)` + post-`wait()` `-SIGKILL` check).

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py` (`_terminate_if_alive`, `_killed_by_signal_or_win32`, `kill_abruptly`, `close`, `run_claude_kill_mid_task`):**
  - `_terminate_if_alive(proc)`: when `os.name != "nt"` and `isinstance(proc, subprocess.Popen)` with `signal.SIGKILL`, invokes `os.kill(proc.pid, sigkill)` directly so missing/reaped processes raise `ProcessLookupError` instead of being suppressed by `Popen.send_signal()`.
  - Added `_killed_by_signal_or_win32(proc, rc)` verifying `rc == -sigkill` after `wait()` on POSIX `subprocess.Popen` instances (closing the natural-exit-into-zombie window on POSIX too).
  - Removed `contextlib.suppress(subprocess.TimeoutExpired)` from `kill_abruptly()`, `close()` (escalation/reap path; `self._proc` remains non-`None` if `wait(timeout=5)` raises so callers can retry), and `run_claude_kill_mid_task`'s `proc.stdout is None` path (`wait(timeout=10)`).
  - Updated `run_claude_kill_mid_task` to reap once (`rc_kill = proc.wait(timeout=10)`) inside the kill branch and gate `saw_prepare`/`killed_while_alive` on `_killed_by_signal_or_win32(proc, rc_kill)` as well.
- **`docs/notes/2026-12-11-sp4-remed-stream-d.md`:** Aligned `#740` Lens 7 row to point to the `#742` POSIX closure here.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `kill_abruptly()` and `run_claude_kill_mid_task` verify both kill dispatch and post-`wait()` exit status before reporting killed state. |
| 2 | Restore, rollback and migration rewind state | not applicable | Harness subprocess kill & reap logic only; no persistent store, snapshot, or migration (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` remain unchanged. |
| 4 | Every path to the same invariant | fixed here | Both `McpStdioClient.kill_abruptly` (Criterion 2 & Criterion 5 fixture) and `run_claude_kill_mid_task` (native) share `_terminate_if_alive` + `_killed_by_signal_or_win32` + non-suppressed `wait()`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Removed `suppress(TimeoutExpired)` in `kill_abruptly()`, `close()`, and `proc.stdout is None`; `close()` keeps `self._proc` intact on `TimeoutExpired` so callers can retry cleanup. |
| 6 | Authority, identity and scope | holds | Unchanged bi-directional `tool_use_id -> tool_name` tracking in `ClaudePrepareKillTracker`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Reap timeouts raise `TimeoutExpired`; on single-owner rehearsal children (assuming no external reaper/PID reuse or competing `SIGKILL`), Win32 `TerminateProcess` pre-exit and POSIX `os.kill(SIGKILL)` `ProcessLookupError` or non-`-SIGKILL` zombie natural exit fail closed (`False` / `RuntimeError`). |
| 8 | What actually left, and to whom | holds | Allowlisted `_ALLOWED_CLAUDE_DIAG_TOOL_NAMES` + counts and `ErrorCode` allowlist remain intact. |
| 9 | The world outside the daemon | fixed here | On Win32 uses handle-backed `TerminateProcess` (`PermissionError` -> `GetExitCodeProcess` -> `proc.returncode`); on POSIX uses `os.kill(pid, SIGKILL)` + post-`wait()` `-SIGKILL` check on single-owner rehearsal children (assuming no competing external `SIGKILL` or out-of-band reaper + PID reuse). |
| 10 | Evidence and oracles | fixed here | Verified with timeout/retry controls (`TimeoutKillShimProc`, `CloseTimeoutProc`), mocked POSIX single-owner controls (`FakePosixPopen` `ProcessLookupError`, zombie `rc=0`, live `rc=-9`), `10/10` killed mutants (`rc=1`), and dual-Python `19 passed` on Win32 at `CODE_SHA` `198e5251302b746dc2f978428ebb9c3bc16fbca5`. |
| 11 | The document agrees with itself | fixed here | Cross-referenced `#742` POSIX closure from `#740` Lens 7 row and recorded exact `CODE_SHA` `198e5251302b746dc2f978428ebb9c3bc16fbca5` receipts. |

### Verification Summary (`CODE_SHA` `198e5251302b746dc2f978428ebb9c3bc16fbca5`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 119.69s (0:01:59)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 120.66s (0:02:00)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`10/10` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK`: verifies `TimeoutKillShimProc`, `CloseTimeoutProc` (retains `_proc` on timeout, succeeds on retry), POSIX `FakePosixPopen` (`ProcessLookupError`, zombie `rc=0`, `SIGKILL` `rc=-9`), `ExitedShimProc`, `LiveShimProc`, `SilentExitedKillProc`, `LiveKilledProc`, `RaceKillProc`, `NoStdoutProc`, bi-directional ID collisions, unknown tool redaction, and `McpStdioClient` retry gating.
  - `m_substring_init_plus_read`, `m_skip_delivery_id_ok_payload_check`, `m_retry_without_idempotency_key`, `m_id_collision_allows_reuse`, `m_optimistic_saw_prepare_before_kill`, `m_unknown_tool_name_leaks`, `m_silent_kill_returncode_ignored`, `m_kill_abruptly_returns_true_unconditionally`, `m_kill_abruptly_suppresses_timeout`, `m_close_clears_proc_on_timeout`: **All `10/10` Killed (`rc=1`)**.
- **Live Native `--mode native` Status:** Pending Step 5.3 OpenRouter credit/token-cap resolution per `#733` (prior live dry-run passed on `9e80c21a`).

---

## Stage-2 Codex Remediation Round 6 Addendum (`#744`, `CODE_SHA` `9ef1388fb83be8a1d9590938cebd96aa5f9f2fca`)

### Finding Summary (`#744`)

`#742` docstring/addendum claims around POSIX `os.kill(proc.pid, SIGKILL)` + `rc == -SIGKILL` overstated attribution by omitting the single-owner assumption (an external competing `SIGKILL` before dispatch still yields `-SIGKILL`, and an out-of-band reaper + PID reuse could signal a recycled PID).

### 1. Invariant

Kill-verification docstrings and fix notes must state the exact platform boundary and external-actor assumptions: natural exits and natural-exit zombies are rejected on single-owner rehearsal children, assuming no competing external `SIGKILL` or out-of-band reaper + PID reuse.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py` (`kill_abruptly`, `_terminate_if_alive`, `_killed_by_signal_or_win32`):** Tightened docstrings and inline POSIX comment (`lines 261, 873, 879-880, 896`) to specify the single-owner assumption (no competing reaper/PID reuse or external `SIGKILL`). Checked `close()` and `run_claude_kill_mid_task`: neither claims attribution immunity against external competing `SIGKILL` or out-of-band reapers.
- **`docs/notes/2026-12-11-sp4-remed-stream-d.md`:** Aligned `#742` Lens 7, Lens 9, and Lens 10 rows to state single-owner POSIX boundary and mocked POSIX vs live Win32 oracle scope accurately.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | Single-owner `kill_abruptly()` and `run_claude_kill_mid_task()` verify dispatch and non-natural exit before marking killed state. |
| 2 | Restore, rollback and migration rewind state | not applicable | Docstrings and fix notes only (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` remain unchanged. |
| 4 | Every path to the same invariant | holds | `_terminate_if_alive` and `_killed_by_signal_or_win32` govern `kill_abruptly`, `close`, and `run_claude_kill_mid_task` consistently. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Explicitly states the single-owner reaping assumption (no out-of-band reaper + PID reuse) alongside non-suppressed `TimeoutExpired`. |
| 6 | Authority, identity and scope | holds | Unchanged bi-directional `tool_use_id -> tool_name` tracking in `ClaudePrepareKillTracker`. |
| 7 | Fail closed at limits and on the unknown | holds | Pre-exit, reap timeout, and natural/zombie non-`-SIGKILL` exits all fail closed (`False` / `TimeoutExpired` / `RuntimeError`). |
| 8 | What actually left, and to whom | holds | Allowlisted diagnostic tool names/counts and `ErrorCode` allowlist remain intact. |
| 9 | The world outside the daemon | fixed here | Docstrings, comments, and `#742`/`#744` notes clearly qualify POSIX `os.kill(pid, SIGKILL)` + `-SIGKILL` as rejecting natural exits/zombies assuming no competing external `SIGKILL` or out-of-band reaper. |
| 10 | Evidence and oracles | fixed here | Distinguishes live Win32 dual-Python `19 passed` from mocked POSIX `FakePosixPopen` (`ProcessLookupError`, zombie `rc=0`, `SIGKILL` `rc=-9`) and `10/10` killed mutants (`rc=1`) at `CODE_SHA` `9ef1388fb83be8a1d9590938cebd96aa5f9f2fca`. |
| 11 | The document agrees with itself | fixed here | Harmonized `#742` Lens rows, `_m2_helpers.py` docstrings, and `#744` receipts at `CODE_SHA` `9ef1388fb83be8a1d9590938cebd96aa5f9f2fca`. |

### Verification Summary (`CODE_SHA` `9ef1388fb83be8a1d9590938cebd96aa5f9f2fca`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 118.53s (0:01:58)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 116.72s (0:01:56)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`10/10` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK` + all `10/10` killed mutants (`rc=1`).
- **Live Native `--mode native` Status:** Pending Step 5.3 OpenRouter credit/token-cap resolution per `#733` (prior live dry-run passed on `9e80c21a`).

---

## Stage-2 Codex Remediation Round 7 Addendum (`#746`, `CODE_SHA` `81f27d5d0cc7b17a582031b8d5c65db2aec5b39b`)

### Finding Summary (`#746`)

`scripts/_m2_helpers.py:873` (`_terminate_if_alive` docstring) said `iff alive`, whereas even on a single-owner child, a POSIX child can exit after `poll()` and `os.kill()` can succeed against the resulting zombie (distinguished post-`wait()` by `_killed_by_signal_or_win32`).

### 1. Invariant

Kill-dispatch helpers and their docstrings must report only kill dispatch (`"appears alive"`) rather than asserting POSIX liveness proof before post-`wait()` signal verification.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py` (`_terminate_if_alive` at line 873):** Changed docstring to `"""Dispatch kill when child appears alive (dispatch outcome only; POSIX zombies need post-wait check)."""`. Checked sibling docstrings (`kill_abruptly` at line 261, `_killed_by_signal_or_win32` at line 896, `run_claude_kill_mid_task` at line 903): none claim `_terminate_if_alive` alone proves POSIX liveness before `wait()`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | `kill_abruptly()` and `run_claude_kill_mid_task()` still gate on both `_terminate_if_alive()` and post-`wait()` `_killed_by_signal_or_win32()`. |
| 2 | Restore, rollback and migration rewind state | not applicable | Docstring & notes update only (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | `_extract_claude_stream_event_fields` and `_parse_claude_stream_json` remain unchanged. |
| 4 | Every path to the same invariant | holds | `_terminate_if_alive` + `_killed_by_signal_or_win32` remain paired across `kill_abruptly()` and `run_claude_kill_mid_task()`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | `_terminate_if_alive` docstring now accurately describes dispatch when the child appears alive vs post-`wait()` POSIX zombie check. |
| 6 | Authority, identity and scope | holds | Unchanged bi-directional `tool_use_id -> tool_name` tracking in `ClaudePrepareKillTracker`. |
| 7 | Fail closed at limits and on the unknown | holds | Pre-exit, reap timeout, and non-`-SIGKILL` POSIX zombie exits fail closed (`False` / `TimeoutExpired` / `RuntimeError`). |
| 8 | What actually left, and to whom | holds | Allowlisted diagnostic tool names/counts and `ErrorCode` allowlist remain intact. |
| 9 | The world outside the daemon | holds | Single-owner Win32 vs POSIX boundary descriptions match code and comments. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `81f27d5d0cc7b17a582031b8d5c65db2aec5b39b`: `v9` seal `ok: true`, `ruff`/`mypy --strict`/`lint-imports` clean, `SYNTH_STREAM_AND_RETRY_CONTROL_OK` + `10/10` killed mutants (`rc=1`), and dual-Python `19 passed`. |
| 11 | The document agrees with itself | fixed here | Aligned `_terminate_if_alive` docstring (`line 873`) with `#742`/`#744` notes and `CODE_SHA` `81f27d5d0cc7b17a582031b8d5c65db2aec5b39b` receipts. |

### Verification Summary (`CODE_SHA` `81f27d5d0cc7b17a582031b8d5c65db2aec5b39b`)

- **Test Seal (`v9` Scratch Seal, `314` files):** `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 120.51s (0:02:00)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 115.15s (0:01:55)`** (`rc=0`)
- **Synthetic Controls & Behavioral Mutants (`10/10` killed `rc=1`):**
  - `SYNTH_STREAM_AND_RETRY_CONTROL_OK` + all `10/10` killed mutants (`rc=1`).
- **Live Native `--mode native` Status:** Pending Step 5.3 OpenRouter credit/token-cap resolution per `#733` (prior live dry-run passed on `9e80c21a`).

---

## F16 Reopen Addendum: Real Git Checkouts & Ground-Truth Task Artifacts (`#760`, observed on `7295c084`, fixed on `CODE_SHA` `034d7b7f9fbe04c321baaab76c68588b516c3dae`)

### Finding Summary (`#755` / `#760`)

`scripts/rehearse_m2.py --mode native` previously called `_seed_synthetic_repo` on `work_dir/repo-x` and `work_dir/repo-y` with `check_x.py` / `check_y.py` and `state.json`, instead of requiring two distinct, clean external real git checkouts (`NativeRealTaskSpec`), validating them before creating `work_dir` artifacts, verifying real repo ground-truth task outputs (`verify_real_task_artifact`), and marking `real_task_provenance` across native (`real_git_checkout`) and fixture (`synthetic_fixture`) receipts.

### 1. Invariant

Native M2 execution must fail closed before seeding or directory creation unless supplied two distinct, clean, non-symlink external real git checkouts with valid ground-truth metadata, verify agent task outputs strictly against independent repository ground truth without synthetic `check_x.py`/`state.json` shortcuts, and record sanitized provenance distinguishing real checkouts from synthetic fixtures.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:** Added `NativeRealTaskSpec`, `load_native_real_task_spec`, `validate_native_real_task_spec`, `verify_real_task_artifact`, and shared helpers (`_is_symlink_or_reparse`, `_validate_safe_rel_path`, `_resolve_repo_relative_path`, `_git_output`, `_compute_repo_ground_truth`, `_inspect_real_git_checkout`). Reused `os_.fs.stat_physical_identity`, `strict_json_loads`, `canonical_json`, `digest_bytes`, and `sanitize_json`. Checked every sibling path validator: both `validate_native_real_task_spec` and `verify_real_task_artifact` share `_resolve_repo_relative_path` (rejecting traversal `../`, drive prefixes, leading slashes, NUL bytes, intermediate symlink/reparse dirs, and symlink/reparse targets).
- **`scripts/rehearse_m2.py`:**
  - `main()`: requires `--owner-approved` AND (`--task-spec` or both `--repo-x` and `--repo-y`) for `--mode native`, returning exit code `2` before creating any `work_dir` directories or invoking `_seed_synthetic_repo`; rejects real-checkout CLI flags under `--mode fixture`.
  - `run_m2_rehearsal(..., native_task_spec=...)` & `_run_m2_rehearsal_inner(...)`: validates `native_task_spec` via `validate_native_real_task_spec` BEFORE `work_dir.mkdir` or `_seed_synthetic_repo`, never seeds `repo_x` or `repo_y` in native mode (`repo-local-control` keeps synthetic local control only), snapshots/restores temporary harness bootstrap files and removes `spec.artifact_rel_path` in `finally:` via `_cleanup_native_repo_files`, keys `l2_verified_targets` by `(str(chk), hid)` and `l2_rcpt` IDs by index so distinct real repos with matching leaf names never collide, and updates `native_gate_ok` + `redact_pairs` for `repo_x`/`repo_y`.
  - Native Criteria 1a/1b/1e/4/5a & `_execute_killed_session_review`: prompts instruct real inspection of `pyproject.toml`, `uv.lock`, `git rev-parse HEAD`, and `git ls-files -- src/*.py src/**/*.py` writing `spec.artifact_rel_path`; unlinks stale artifacts between 1a -> 1b -> 1e -> 4; asserts `verify_real_task_artifact` `ok is True` and `obs_bx["project_name"] != obs_by["project_name"]` / `obs_bx["git_head"] != obs_by["git_head"]`; exercises Criterion 4 variant via real `repo_y` through `_exercise_real_repo_variant_roundtrip` (`_build_served_ack_payloads` shared with `_run_fixture_skill_roundtrip`, zero `state.json`/`check_y.py` dependency); targets `spec.kill_read_target_rel_path` in Criterion 5a and `_execute_killed_session_review`; records `real_task_provenance` in both native and fixture receipts.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | Pre-existing bootstrap configs in real checkouts are snapshotted before write and restored/cleaned along with `spec.artifact_rel_path` inside `finally:` via `_cleanup_native_repo_files`, while artifact files are unlinked before Criterion 1a, 1b, 1e, and 4 so stale files cannot satisfy later runs. |
| 2 | Restore, rollback and migration rewind state | not applicable | M2 validation and harness orchestration only; no durable schema migration or restore epoch code touched (`src/` untouched). |
| 3 | Old binaries, old data, version fences | holds | Fixture receipts retain all existing schema fields while explicitly emitting `real_task_provenance` (`repo_origin_kind="synthetic_fixture"`, `synthetic_repos_seeded=True`). |
| 4 | Every path to the same invariant | fixed here | CLI (`main`), programmatic API (`run_m2_rehearsal`), `load_native_real_task_spec`, `validate_native_real_task_spec`, and `verify_real_task_artifact` enforce identical fail-closed spec/traversal/git checks; `_build_served_ack_payloads` and `_resolve_repo_relative_path` eliminate duplicate paths. |
| 5 | Concurrency, shutdown and cutoffs | holds | `try ... finally` in `run_m2_rehearsal` guarantees bootstrap/artifact cleanup on exceptions; `git` calls run synchronously per validation step with `check=True`. |
| 6 | Authority, identity and scope | fixed here | Rejects repos inside or overlapping `work_dir`, overlapping each other, sharing root commits (`git rev-list --max-parents=0 HEAD`), matching `[project].name`, subdirectory roots (`--show-toplevel != resolved_repo`), dirty trees, or synthetic `check_x.py`/`check_y.py` markers; native `native_gate_ok` requires `real_git_checkout` + `synthetic_repos_seeded is False`. |
| 7 | Fail closed at limits and on the unknown | fixed here | `verify_real_task_artifact` never raises on traversal, malformed/duplicate-key JSON, missing files, symlinks/reparse points, missing keys, or `bool` passed as `tracked_src_py_count`, returning `ok=False` with `errors`; CLI/API exit `2` / raise `ValueError` before seeding when spec is missing or invalid. |
| 8 | What actually left, and to whom | fixed here | `validate_native_real_task_spec` omits raw paths and scrubs provenance through `sanitize_json(..., redact_pairs)` (zero `C:\Users` / `C:/Users` leaks); `rehearse_m2` adds `repo_x` and `repo_y` to `redact_pairs`; CLI invalid-spec stderr prints only exception type (`reason={type(exc).__name__}`). |
| 9 | The world outside the daemon | fixed here | Checks `is_symlink()`, Win32 `FILE_ATTRIBUTE_REPARSE_POINT`, and `os_.fs.stat_physical_identity` on `work_dir`, repo roots, `pyproject.toml`, `uv.lock`, intermediate parents, and target artifact/kill files; verifies `git` clean index and independent `tomllib` / SHA-256 / `git` ground truth. |
| 10 | Evidence and oracles | fixed here | Verified against `v10` LF seal (`sha256:5d6b2f9c...` `ok: true`), dual-Python `23 passed` (`3.14.3` & `3.11.9`, covering all 4 new F16 tests + positive/negative twins), `5/5` killed F16 behavioral mutants (`rc=1`), and live Windows `--mode native --owner-approved` dry-run on clones of `super-brain2` (`363` src `.py`) + `shared-agent-brain` (`73` src `.py`). |
| 11 | The document agrees with itself | fixed here | Appended exact `#760` F16 reopen notes and verification receipts matching `CODE_SHA` `034d7b7f9fbe04c321baaab76c68588b516c3dae` verbatim; committed `docs/notes/sp4-0-receipts/` and `docs/notes/sp4-5-m2-receipts/` remain untouched until Step 5 final promotion. |

### Verification Summary (`CODE_SHA` `034d7b7f9fbe04c321baaab76c68588b516c3dae`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `Success: no issues found in 366 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 135.74s (0:02:15)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 132.46s (0:02:12)`** (`rc=0`)
- **Isolated F16 Behavioral Mutants (`5/5` killed `rc=1`):**
  - `m1_f16_native_missing_spec_bypass` (CLI bypass without `--repo-x`/`--repo-y`/`--task-spec`): **Killed (`rc=1`)**
  - `m2_f16_dirty_checkout_bypass`: **Killed (`rc=1`)**
  - `m3_f16_artifact_count_bool_or_skip_bypass`: **Killed (`rc=1`)**
  - `m4_f16_synthetic_check_marker_bypass`: **Killed (`rc=1`)**
  - `m5_f16_same_root_commit_bypass` (distinct `[project].name` fork sharing root commit): **Killed (`rc=1`)**
- **Live Windows Real-Checkout Native M2 Dry-Run (`rehearse_m2 --mode native --owner-approved`, temp clones of `super-brain2` & `shared-agent-brain`):**
  - O9 `claude-openrouter` verified `7/7` (`rcpt-sp4-o9-claude-openrouter-9b69e537`); M2 receipt `passed=true`, `receipt_kind="native"`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true` (`os_pid=15452`, `saw_prepare_before_kill=true`, `killed_while_alive=true`, `captured_events_count=21`, `branch_taken="skill_review_pending_fallback"`), `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`), `0` private-path/secret leaks.

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#763`, observed on `2b97638a`, fixed on `CODE_SHA` `6b3eec1fb6dd7295a3cfbcc3633fb7bb325b38ac`)

### Findings Summary (`#763` F1-F5)

1. **F1 (Criterion 4 Variant Self-Write Shortcut):** `_exercise_real_repo_variant_roundtrip` self-wrote expected `spec.artifact_rel_path` ground-truth JSON in native mode instead of executing the real Codex host against `s_var_ref`.
2. **F2 (Mid-Run Baseline Drift & `python -O` Stripped `assert`s):** `verify_real_task_artifact` verified against live checkout truth without comparing against baseline `expected_truth`, and acceptance checks in `scripts/rehearse_m2.py` used bare `assert` statements stripped by `python -O`.
3. **F3 (Bootstrap Cleanup, Journal, Retries, & Hardlink Safety):** Native bootstrap/artifact cleanup lacked pinned path/hardlink checks (`st_nlink <= 1`), durable rollback journal/backups, transient `OSError` retries, strict post-cleanup verification, and non-suppressed cleanup errors.
4. **F4 (Git Env Spoofing, Shallow Clones, & Hidden Index Flags):** `_git_output` inherited caller `GIT_*` overrides, shallow clones were not rejected, and `git status` alone missed `--skip-worktree`, `--assume-unchanged`, and `status.showUntrackedFiles=no` bypasses.
5. **F5 (CLI Uncaught Spec/Checkout Exceptions):** `main()` called `validate_native_real_task_spec` outside its `try ... except` guard, raising raw tracebacks instead of returning exit code `2` with sanitized stderr.

### 1. Invariant

Native M2 validation, agent execution, artifact verification, and checkout cleanup must enforce pinned non-hardlinked paths, clean non-shallow unspoofed git state, baseline-locked real-host verification that survives `python -O`, and non-suppressed journaled restoration with fail-closed sanitized CLI errors.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Added `_clean_git_env()` (strips inherited `GIT_*` overrides other than `GIT_EXEC_PATH`/`GIT_PYTHON_GIT_EXECUTABLE` and sets `GIT_TERMINAL_PROMPT=0` while preserving Windows system `core.autocrlf`) used by `_git_output()`.
  - Hardened `_resolve_repo_relative_path()` and `_compute_repo_ground_truth()` (`pyproject.toml`, `uv.lock`) to check intermediate directory components, reject non-directory parents, reject hardlinks (`st_nlink > 1`), and reject shallow clones (`--is-shallow-repository != "false"` or `<git-dir>/shallow` present).
  - Added `_check_clean_git_tree_strict()` running `git -c core.fsmonitor=false -c core.untrackedCache=false -c status.showUntrackedFiles=all -c status.ignoreSubmodules=none -c core.excludesfile= status --porcelain=v1 -uall` and `git ls-files -v` (every line must start with `"H "`, catching `--skip-worktree` `'S'` and `--assume-unchanged` `'h'`).
  - Added optional `expected_truth: Mapping[str, Any] | None = None` baseline-drift validation to `verify_real_task_artifact()`.
- **`scripts/rehearse_m2.py`:**
  - Added `_require()`, `_unlink_pinned_repo_artifact()`, `_retry_fs_op()`, `_apply_native_bootstrap_with_journal()` (persists `work_dir/native_bootstrap_journal.json` + `work_dir/bootstrap_backups/` and snapshots existing `graphify-out/cache/last_query_stamp` cleanly when present), `_cleanup_native_repo_files()` (verifies pinned paths/links, retries transient `OSError`, never suppresses restore errors, verifies clean git trees via `_check_clean_git_tree_strict`, raises `RuntimeError` on dirty/failed restore), and `_deliveries_count_for_principal()`.
  - Removed `_exercise_real_repo_variant_roundtrip`; converted Criteria 1a/1b/1e/2/3/4/5 and fallback acceptance `assert` checks to `_require(...)` (keeping runtime enforcement intact under `python -O`); updated native Criterion 4 to invoke real `run_codex_mcp_task` with `s_var_ref` against `repo_y`, verify `verify_real_task_artifact(..., expected_truth=exp_truth_y)`, and verify `verify_m2_read_ack` + delivery increments.
  - Updated Criterion 3 local-control Codex prompt cleanly for `repo-local-control/check_ctrl.py` vs real-checkout `SKILL.md` control; added `bootstrap_cleanup_verified` to native gate & receipt; wrapped `main()` native spec loading/validation in `try ... except (OSError, ValueError, BrainError, subprocess.SubprocessError)` returning exit code `2` with `error=invalid_native_task_spec reason={type(exc).__name__}`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `_apply_native_bootstrap_with_journal` writes durable `bootstrap_backups/` + `native_bootstrap_journal.json` before modifying target files, and `finally:` runs `_cleanup_native_repo_files` raising `RuntimeError` if cleanup leaves dirty state or fails. |
| 2 | Restore, rollback and migration rewind state | fixed here | Pre-existing tracked/bootstrap files (including `graphify-out/cache/last_query_stamp` when present) are restored byte-for-byte from `backups` and newly created bootstrap files/dirs are unlinked/pruned cleanly in reverse order, verified by `_check_clean_git_tree_strict`. |
| 3 | Old binaries, old data, version fences | holds | Additive `bootstrap_cleanup_verified` receipt field preserves existing `sp4-5-m2-receipt-v1` schema keys and fixture provenance controls (`allow_fixture` boundary untouched). |
| 4 | Every path to the same invariant | fixed here | Native Criteria 1a, 1b, 1e, and 4 all invoke real host runners (`run_claude_mcp_task` / `run_codex_mcp_task`), unlink stale artifacts before runs, pass `expected_truth` to `verify_real_task_artifact`, and enforce acceptance invariants via `_require` (active under `python -O`). |
| 5 | Concurrency, shutdown and cutoffs | fixed here | `_retry_fs_op` retries bounded transient `OSError`s (`PermissionError`/sharing locks) during cleanup instead of suppressing errors, and `cleanup_native_fn` runs idempotently once across normal return and exception teardown. |
| 6 | Authority, identity and scope | fixed here | `_resolve_repo_relative_path` validates every existing parent directory and target (`_is_symlink_or_reparse`, `is_dir()`, `st_nlink <= 1`, `is_relative_to`), and Criterion 4 binds delivery counts to `cred_codex_y.principal.principal_id`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Shallow clones, hardlinked targets, `GIT_*` overrides, `--skip-worktree`/`--assume-unchanged`/`showUntrackedFiles=no` dirtiness, baseline drift (`expected_truth`), `python -O` runs, and invalid CLI specs all fail closed (`ValueError` / `ok=False` / `RuntimeError` / CLI exit `2`). |
| 8 | What actually left, and to whom | fixed here | CLI `main()` invalid-spec errors print only sanitized `error=invalid_native_task_spec reason={type(exc).__name__}`, and native receipts/docs scrub paths with `0` private-path or secret leaks. |
| 9 | The world outside the daemon | fixed here | Preserves system/repo `core.autocrlf` while stripping inherited `GIT_*` env overrides and passing explicit `-c` flags (`core.fsmonitor=false`, `core.untrackedCache=false`, `status.showUntrackedFiles=all`, `status.ignoreSubmodules=none`, `core.excludesfile=`) + `git ls-files -v`. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `6b3eec1fb6dd7295a3cfbcc3633fb7bb325b38ac`: `v10` seal `ok: true` before/after, `ruff`/`mypy --strict`/`lint-imports` clean, `#763` behavioral guards + `6/6` killed mutants (`rc=1`), `23 passed` across Python `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` dry-run under `python -O` (`passed=true`, `bootstrap_cleanup_verified=true`, both clones strictly clean after E2E). |
| 11 | The document agrees with itself | fixed here | Added `#763` F1-F5 addendum and exact verification receipts tied to `CODE_SHA` `6b3eec1fb6dd7295a3cfbcc3633fb7bb325b38ac` with `.verification/task9-seal.json` diff strictly limited to `scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, and `tests/integration/test_sp4_remed_d_m2.py`. |

### Verification Summary (`CODE_SHA` `6b3eec1fb6dd7295a3cfbcc3633fb7bb325b38ac`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `Success: no issues found in 366 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 180 files, 1176 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 142.48s (0:02:22)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 136.14s (0:02:16)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 134.36s (0:02:14)`** (`rc=0`)
- **Isolated `#763` Behavioral Guards & Single-Fault Mutants (`6/6` killed `rc=1`):**
  - `ALL_763_BEHAVIORAL_GUARDS_PASSED=True`: verifies `verify_real_task_artifact(..., expected_truth=...)` baseline drift rejection, `python -O` `_require` enforcement, journaled bootstrap + byte-exact restore + `RuntimeError` on dirty cleanup, hardlink rejection (`st_nlink > 1`), `--skip-worktree`, `--assume-unchanged`, `status.showUntrackedFiles=no`, `GIT_DIR` env override stripping, shallow clone rejection, and sanitized CLI exit code `2`.
  - `M1_verify_artifact_field_check_bypass`, `M2_root_commits_disjoint_bypass`, `M3_expected_truth_drift_bypass`, `M4_ls_files_v_hidden_flag_bypass`, `M5_native_require_spec_bypass`, `M6_require_noop_under_O`: **All `6/6` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 Dry-Run (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `super-brain2` & `shared-agent-brain`):**
  - Verified on exact code bytes of `6b3eec1fb6dd7295a3cfbcc3633fb7bb325b38ac`: `passed=true`, `receipt_kind="native"`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean via `git status --porcelain=v1 -uall` & `git ls-files -v` post-run (`0` leaks).

---

## Stage-2 Codex `#765` Findings 1-6 Addendum (observed on `9a49af98`, fixed on `CODE_SHA` `4b08750478da96fc0b77b957a6448ba9983442fb`)

### Findings Summary (`#765`)

1. **Finding 1 (`Criterion 4` variant application & delivery binding):** Prompt previously supplied the full task schema so Codex could succeed without following the served `s_var_ref` skill, and delivery counting lacked exact `delivery_id` / `task_id` / `served_receipt_id` binding.
2. **Finding 2/3 (`Checkout baseline HEAD/tree & clean diff`):** `verify_real_task_artifact` and post-cleanup checks needed to pin `git_tree` (`HEAD^{tree}`), detect uncommitted source edits (`tracked_src_py_count` invariant edits), and verify `HEAD` + `HEAD^{tree}` + `git diff <baseline_head>` after cleanup so late commits or clean branch switches fail closed.
3. **Finding 3 (`Per-retry ancestor/leaf revalidation`):** Bootstrap writes, artifact unlinks, file restores, and directory pruning needed full ancestor + target revalidation (`_resolve_repo_relative_path` / `_resolve_repo_dir_for_prune`) on every retry attempt.
4. **Finding 3 (`Atomic durable journal & failure preservation`):** Journal needed atomic temp+fsync+`os.replace` writes, pre-write recording of `repo_baselines`, `created_dirs`, `task_artifacts`, and `entries`, and preservation of restoration mappings when cleanup fails.
5. **Finding 4 (`Ignored/excluded harness paths & submodule ignore config`):** Git admission and cleanup checks needed `--ignore-submodules=none`, `-c diff.ignoreSubmodules=none`, and `--ignored=matching` inspection across harness-relevant paths and non-`__pycache__` Python files under `src/`.
6. **Finding 5 (`Second validation traceback path`):** Dedicated `NativeTaskSpecError(ValueError)` ensures any native checkout/spec/git failure inside `run_m2_rehearsal` after CLI preflight still exits `2` with sanitized stderr.

### 1. Invariant

Native M2 execution must cryptographically bind Criterion 4 variant use to variant-only content and the exact invocation's delivery/ack tuple, lock checkout integrity to the approved baseline `HEAD`/`HEAD^{tree}` and unhidden working tree across admission, artifact verification, and atomic journaled cleanup, and report every checkout/spec rejection with sanitized exit code `2`.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Added `NativeTaskSpecError(ValueError)` raised across `_validate_safe_rel_path`, `_resolve_repo_relative_path`, `_compute_repo_ground_truth`, `_check_clean_git_tree_strict`, `_inspect_real_git_checkout`, `load_native_real_task_spec`, and `validate_native_real_task_spec`.
  - Extended `_compute_repo_ground_truth` and `validate_native_real_task_spec` provenance with `git_tree` (`HEAD^{tree}`).
  - Added `_HARNESS_RELEVANT_BASE_PATHS` and `_find_ignored_harness_paths` (`--ignored=matching` on harness files + non-`__pycache__` `*.py` under `src/`); hardened `_check_clean_git_tree_strict` with `--ignore-submodules=none`, `-c diff.ignoreSubmodules=none`, ignored/excluded harness-path rejection, and optional `expected_head` / `expected_tree` + `git diff <expected_head>` enforcement.
  - Extended `verify_real_task_artifact` with `required_extra_fields` (`variant_marker` check), `allowed_modified_rels` (journaled temp files only), `git_tree` baseline drift check, clean-tree / hidden-flag / ignored-path verification outside allowed outputs.
- **`scripts/rehearse_m2.py`:**
  - Added `_atomic_write_bytes` (`fsync` + `os.replace`) and `_resolve_repo_dir_for_prune`; rewrote `_unlink_pinned_repo_artifact`, `_apply_native_bootstrap_with_journal`, and `_cleanup_native_repo_files` so every write/restore/unlink/prune retry revalidates ancestors and target via `_resolve_repo_relative_path` / `_resolve_repo_dir_for_prune` inside `_retry_fs_op`, writes full `repo_baselines`/`created_dirs`/`task_artifacts`/`entries` atomically before touching checkouts, preserves all restoration mappings on `cleanup_failed`, and verifies baseline `expected_head`/`expected_tree` in `_cleanup_native_repo_files`.
  - Updated Criterion 4 (`var_prompt` serialized via `json.dumps`, avoiding `PrivacyFilter` `[project].requires-python` redaction, embedding per-run `variant_marker`; `vu_prompt` omits both schema fields and `variant_marker` so Codex must fetch & follow `s_var_ref` `L1` `SKILL.md`), bound exact `vu_deliv`/`vu_task` via `_deliveries_ids_for_principal` + `_wait_for_unique_new_delivery` + `read_ack["served_receipt_id"] == served["served_receipt_id"]`, recorded `variant_application_verified` in `criteria["4_variant_coexistence_and_pin_isolation"]` and `overall_passed`, and caught `NativeTaskSpecError` in `main()` returning exit `2` with `error=invalid_native_task_spec reason=NativeTaskSpecError`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `_apply_native_bootstrap_with_journal` writes `repo_baselines`, `created_dirs`, `task_artifacts`, and `entries` atomically via `_atomic_write_bytes` (`fsync` + `os.replace`) BEFORE creating directories or writing targets. |
| 2 | Restore, rollback and migration rewind state | fixed here | `_cleanup_native_repo_files` checks `expected_head` + `expected_tree` + `git diff <expected_head>` and preserves full restoration mappings when `"status": "cleanup_failed"` occurs. |
| 3 | Old binaries, old data, version fences | holds | Additive `git_tree` provenance and `variant_application_verified` keys preserve existing `sp4-5-m2-receipt-v1` fields and fixture isolation (`allow_fixture` untouched). |
| 4 | Every path to the same invariant | fixed here | `main()` catches `NativeTaskSpecError` across both CLI preflight and `run_m2_rehearsal`; `_find_ignored_harness_paths` + baseline checks cover both admission and `verify_real_task_artifact` + post-cleanup. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | `_unlink_pinned_repo_artifact`, `_cleanup_native_repo_files`, and `_apply_native_bootstrap_with_journal` revalidate ancestor + target physical safety inside every `_retry_fs_op` attempt. |
| 6 | Authority, identity and scope | fixed here | Criterion 4 requires exact per-run `variant_marker` obtained exclusively from `s_var_ref`, single unique new `delivery_id` (`_wait_for_unique_new_delivery`), matching `task_id` & `served_receipt_id`, and strict `git_tree`/`git_head` baseline lock. |
| 7 | Fail closed at limits and on the unknown | fixed here | `.git/info/exclude`, `.gitignore` hiding harness targets or `src/*.py`, `submodule.*.ignore`, late commits, same-count source edits, missing `variant_marker`, duplicate deliveries, and `python -O` all fail closed. |
| 8 | What actually left, and to whom | fixed here | Verified `PrivacyFilter` returns `redacted_count=0` on `var_prompt`, CLI emits sanitized `reason=NativeTaskSpecError` on second-validation failures, and committed notes/receipts have `0` private-path/secret leaks. |
| 9 | The world outside the daemon | fixed here | `_resolve_repo_dir_for_prune` avoids directory `st_nlink > 1` false failures while enforcing component-wise symlink/reparse and containment checks; `--ignore-submodules=none` + `-c diff.ignoreSubmodules=none` override repo submodule ignore config. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `4b08750478da96fc0b77b957a6448ba9983442fb`: `v10` seal `ok: true`, `ruff`/`mypy --strict`/`lint-imports` clean, `#765` behavioral guards + `5/5` killed mutants (`rc=1`), `23 passed` across Python `3.14.3`, `3.14.3 -O`, `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `-O` (`passed=true`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, both clones clean). |
| 11 | The document agrees with itself | fixed here | Recorded `#765` Findings 1-6 addendum and exact verification receipts tied to `CODE_SHA` `4b08750478da96fc0b77b957a6448ba9983442fb`. |

### Verification Summary (`CODE_SHA` `4b08750478da96fc0b77b957a6448ba9983442fb`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `Success: no issues found in 366 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 180 files, 1176 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 137.75s (0:02:17)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 137.34s (0:02:17)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 136.97s (0:02:16)`** (`rc=0`)
- **Isolated `#765` Behavioral Guards & Single-Fault Mutants (`5/5` killed `rc=1`):**
  - `ALL_765_BEHAVIORAL_GUARDS_PASSED=True`: verifies `variant_marker` requirement in `verify_real_task_artifact`, same-count `src/` edit & late-commit `HEAD`/`HEAD^{tree}` rejection, atomic journal + `created_dirs`/`task_artifacts` + backup preservation on `cleanup_failed` + `src/__pycache__/*.pyc` tolerance, `.git/info/exclude` artifact/`src/*.py` rejection, and `NativeTaskSpecError` sanitized CLI exit `2` on post-preflight validation failure.
  - `M765_1_extra_fields_bypass`, `M765_2_tree_drift_check_bypass`, `M765_3_ignored_harness_paths_bypass`, `M765_4_journal_preserves_mapping_bypass`, `M765_5_second_validation_traceback_bypass`: **All `5/5` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 Dry-Run (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `super-brain2` & `shared-agent-brain`):**
  - `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=4b08750478da96fc0b77b957a6448ba9983442fb`, `git_tree=7507dbf770b1f8bd421d88b626b7390bd20382fa`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex `#767` Findings 1-6 Addendum (observed on `d178d13c`, fixed on `CODE_SHA` `20182460100da8c3693401dd58cdbdc0a2d0c4c6`)

### Findings Summary (`#767`)

1. **Finding 1 (`Criterion 4` direct invocation binding & non-authoring marker):** `var_prompt` previously contained `variant_marker`, and DB-only delivery selection did not verify `vu_run` itself issued `prepare_task`, `get_artifact`, and `record_outcome` for that `delivery_id`/`task_id`.
2. **Finding 2/3 (`Pre-cleanup baseline/root pinning before disk mutation`):** `_cleanup_native_repo_files` previously mutated paths before checking `HEAD`/`HEAD^{tree}`, and per-retry path checks did not pin physical root directory identity via `stat_physical_identity`.
3. **Finding 2/3 (`-z` porcelain & rename source/destination checks):** `verify_real_task_artifact` previously split porcelain text on ` -> ` keeping only destination and missed non-ASCII / quoted filenames or staged renames from tracked files into allowed outputs.
4. **Finding 3 (`Journal failure preservation & initially absent graphify stamp`):** Corrupted-journal fallback previously started from `{}` (losing backup mappings) and did not record `graphify-out/cache/last_query_stamp` intent when initially absent.
5. **Finding 4 (`Ignored subdirectories under src/ & submodules`):** `status --ignored=matching` could collapse an ignored `src/` directory into `dir/`, and hidden index flags inside submodules escaped checks.
6. **Finding 5 (`Complete second-pass NativeTaskSpecError wrapping`):** `_compute_repo_ground_truth`, `_inspect_real_git_checkout`, `load_native_real_task_spec`, and `run_m2_rehearsal` needed complete exception translation (`TOMLDecodeError`, `UnicodeDecodeError`, `OSError`, `CalledProcessError`) into `NativeTaskSpecError`.

### 1. Invariant

Native M2 execution must cryptographically bind Criterion 4 to a fresh `--ephemeral` apply invocation reading a marker added after authoring, validate physical root identity and baseline `HEAD`/`HEAD^{tree}` BEFORE mutating or cleaning checkouts, reject NUL-parsed renames, ignored subtrees, and submodule flags fail-closed, preserve complete journal intent across errors, and translate every checkout/spec failure into `NativeTaskSpecError`.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Updated `_parse_codex_jsonl` to capture `result` on `mcp_tool_call` items and added `extract_codex_mcp_tool_payload`.
  - Fixed `_stat_phys_id` (`os_.physical.stat_physical_identity` with fallback adapter) used by both `_is_symlink_or_reparse` and `stat_root_identity_token`; added `expected_root_identity` checks to `_resolve_repo_relative_path`, `_inspect_real_git_checkout`, and `_check_clean_git_tree_strict`.
  - Added `_git_output_bytes`, `_parse_porcelain_z` (NUL-delimited, preserves both `path1` and `path2` on renames/copies), `_check_submodule_cleanliness` (`160000` gitlinks recursive check), and `verify_pre_cleanup_checkout_state`; updated `_find_ignored_harness_paths` to use `git ls-files -z -o -i --exclude-standard` so files beneath ignored `src/` subdirectories are enumerated individually; updated `verify_real_task_artifact` to reject any `R`/`C` porcelain entry and check both paths.
  - Wrapped `_compute_repo_ground_truth` (`TOMLDecodeError`/`UnicodeDecodeError`/`OSError`/`CalledProcessError`), `_inspect_real_git_checkout`, `_check_clean_git_tree_strict`, and `load_native_real_task_spec` cleanly in `NativeTaskSpecError`.
- **`scripts/rehearse_m2.py`:**
  - Updated `_unlink_pinned_repo_artifact`, `_resolve_repo_dir_for_prune`, `_apply_native_bootstrap_with_journal`, and `_cleanup_native_repo_files`: `_apply_native_bootstrap_with_journal` records `graphify-out/cache/last_query_stamp` intent (`pre_existed: True/False`) for both repos, returns `(allowed_temp_rels, last_journal_doc)`, and revalidates `expected_root_identity` per write retry; `_cleanup_native_repo_files` runs `verify_pre_cleanup_checkout_state` BEFORE mutating either repo (skipping mutation on drifted/blocked repos), passes `expected_root_identity` per retry, and seeds journal updates from `fallback_journal_doc` if the journal file is unreadable/corrupt.
  - Updated Criterion 4 (`var_prompt` omits `variant_marker`; driver applies server-side `skill_patch` to embed `variant_marker` post-authoring; `vu_run` runs `--ephemeral` without `variant_marker` or schema keys and is verified directly via `vu_run["parsed"]["mcp_calls"]` `prepare_task` result -> `vu_task`/`vu_deliv`, `get_artifact` -> `id`/`skill_id` + rev, and `record_outcome` -> `vu_deliv`/`vu_task`/`served_receipt_id`).
  - Wrapped `run_m2_rehearsal` native validation block in `NativeTaskSpecError`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `_apply_native_bootstrap_with_journal` records `graphify-out/cache/last_query_stamp` even when `pre_existed=False`, persists every step atomically, and `_cleanup_native_repo_files` restores from `fallback_journal_doc` if the on-disk journal was corrupted or half-written. |
| 2 | Restore, rollback and migration rewind state | fixed here | `_cleanup_native_repo_files` checks `verify_pre_cleanup_checkout_state` (root physical identity, `HEAD`, `HEAD^{tree}`, authorized owned paths) BEFORE unlinking or overwriting any file on disk. |
| 3 | Old binaries, old data, version fences | holds | Additive `"result"` in `_parse_codex_jsonl` and `expected_root_identity` defaults preserve existing callers and fixture parity (`23 passed`). |
| 4 | Every path to the same invariant | fixed here | `extract_codex_mcp_tool_payload`, `_parse_porcelain_z`, `_find_ignored_harness_paths` (`ls-files -z -o -i`), `_check_submodule_cleanliness`, and `NativeTaskSpecError` wrapping cover admission, artifact verification, and post-cleanup uniformly. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | `_unlink_pinned_repo_artifact`, `_apply_native_bootstrap_with_journal`, and `_cleanup_native_repo_files` re-pin physical root identity (`stat_root_identity_token`), ancestors, and leaf on every `_retry_fs_op` iteration. |
| 6 | Authority, identity and scope | fixed here | `var_prompt` never contains `variant_marker` (added via post-authoring `skill_patch`), and `vu_run`'s own JSONL `mcp_calls` trace is verified against `vu_task`, `vu_deliv`, `s_var_ref`, and `served_receipt_id`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Staged renames (`R`/`C`), NUL-quoted/` -> ` names, ignored `src/` subdirs, dirty submodules, root directory swaps, branch switches before cleanup, corrupted journals, and `TOMLDecodeError`/`UnicodeDecodeError` all fail closed (`NativeTaskSpecError` / `ok=False` / `RuntimeError`). |
| 8 | What actually left, and to whom | fixed here | All second-pass ground-truth/checkout errors normalize to `NativeTaskSpecError` caught in `main()` emitting sanitized `error=invalid_native_task_spec reason=NativeTaskSpecError` (`exit 2`, `0` path leaks). |
| 9 | The world outside the daemon | fixed here | `_stat_phys_id` binds `os_.physical.stat_physical_identity` (fixing earlier `os_.fs` no-op check) on Win32 volume/object IDs, and `git -z` handles arbitrary OS filename encodings without shell/C-escape mangling. |
| 10 | Evidence and oracles | fixed here | Verified on `CODE_SHA` `20182460100da8c3693401dd58cdbdc0a2d0c4c6`: `v10` seal `ok: true` before/after, `ruff`/`mypy --strict`/`lint-imports` clean, `#767` behavioral guards + `6/6` killed mutants (`rc=1`), `23 passed` across Python `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `-O` (`passed=true`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, both clones clean). |
| 11 | The document agrees with itself | fixed here | Recorded `#767` Findings 1-6 addendum and exact verification receipts tied to `CODE_SHA` `20182460100da8c3693401dd58cdbdc0a2d0c4c6`. |

### Verification Summary (`CODE_SHA` `20182460100da8c3693401dd58cdbdc0a2d0c4c6`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e` -> `{"ok": true}` (before & after).
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict --follow-imports=silent src scripts/_m2_helpers.py scripts/rehearse_m2.py tests/integration/test_sp4_remed_d_m2.py` -> `Success: no issues found in 366 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 180 files, 1176 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 137.42s (0:02:17)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 137.58s (0:02:17)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 140.10s (0:02:20)`** (`rc=0`)
- **Isolated `#767` Behavioral Guards & Single-Fault Mutants (`6/6` killed `rc=1`):**
  - `ALL_767_BEHAVIORAL_GUARDS_PASSED=True`: verifies `extract_codex_mcp_tool_payload`, staged rename rejection & NUL-parsed non-ASCII/` -> ` handling, ignored `src/` subdir `.py` rejection, corrupted journal `fallback_journal_doc` + absent `graphify` stamp removal, pre-cleanup drift refusal without file mutation, root directory swap rejection (`expected_root_identity`), and invalid UTF-8/TOML `NativeTaskSpecError` translation.
  - `M767_1_rename_source_side_bypass`, `M767_2_pre_cleanup_identity_bypass`, `M767_3_root_identity_swap_bypass`, `M767_4_corrupt_journal_fallback_bypass`, `M767_5_ignored_src_subtree_bypass`, `M767_6_toml_decode_raw_traceback_bypass`: **All `6/6` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 Dry-Run (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `super-brain2` & `shared-agent-brain`):**
  - `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=20182460100da8c3693401dd58cdbdc0a2d0c4c6`, `git_tree=981b10d6ff68235a098f06152739831dc5460be`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#769`, observed on `382bf202`, fixed on `CODE_SHA` `de2c673f9dded2e64e2758f82c2eb0cbf2d71361`)

### Findings Summary (`#769` F1-F5)

1. **F1 (Criterion 4 Can Credit Failed Tool Calls):** `get_matches` and `out_matches` in `scripts/rehearse_m2.py` checked tool suffixes and `arguments` while ignoring `server`, `status`, `error`, `isError`/`is_error`, and tool result payloads (`ok`, `served_receipt_id`, `resources`).
2. **F2 (Cleanup Can Destroy Intervening Edits):** `verify_pre_cleanup_checkout_state` ran only once before mutation loops, while per-retry operations did not re-verify `HEAD` / `HEAD^{tree}` or written-bootstrap-file SHA-256 digests (`expected_written_hashes`).
3. **F3 (Journal Finalization Can Erase Recovery Mappings):** `fallback_journal_doc` returned only on normal exit from `_apply_native_bootstrap_with_journal`, and readable incomplete disk journals (`{"entries": []}`) replaced non-empty fallback recovery mappings instead of merging.
4. **F4 (Ignored Python Sources Inside Submodules Unchecked):** `_check_submodule_cleanliness` checked submodule `git status` and `ls-files -v` but omitted `_find_ignored_harness_paths` inside initialized submodules.
5. **F5 (Raw `RuntimeError` Traceback on Py 3.11 Symlink Loop):** On Python 3.11, `Path.resolve(strict=True)` raises `RuntimeError` on cyclic symlinks, which was absent from `NativeTaskSpecError` catch blocks in `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py`.

### 1. Invariant

Native M2 validation, Criterion 4 invocation binding, per-retry checkout cleanup, recovery journal persistence, and submodule hygiene checks must fail closed on external edits, incomplete/failed tool calls, ignored submodule sources, and Python 3.11 cyclic-symlink `RuntimeError`s without discarding recovery mappings or emitting raw tracebacks.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Updated `_parse_codex_jsonl()` to capture `status` and updated `extract_codex_mcp_tool_payload()` to return `None` when `error is not None`, `status not in (None, "completed")`, or `isError`/`is_error` is `True`.
  - Added `verify_repo_baseline_pinned()` re-checking root physical identity, `HEAD`, and `HEAD^{tree}` before every cleanup mutation, raising `NativeTaskSpecError` on drift or resolution failure.
  - Updated `_check_submodule_cleanliness()` to recursively execute `_find_ignored_harness_paths(sub_dir, extra_paths=extra_harness_paths)` on every initialized `160000` gitlink submodule, and threaded `extra_harness_paths` from `_check_clean_git_tree_strict()`, `verify_pre_cleanup_checkout_state()`, and `verify_real_task_artifact()`.
  - Added `RuntimeError` to every `Path.resolve` / stat / checkout inspection handler across `stat_root_identity_token()`, `_resolve_repo_relative_path()`, `_compute_repo_ground_truth()`, `_check_clean_git_tree_strict()`, `verify_repo_baseline_pinned()`, `verify_pre_cleanup_checkout_state()`, `_inspect_real_git_checkout()`, and `validate_native_real_task_spec()`.
- **`scripts/rehearse_m2.py`:**
  - Extracted `_verify_criterion4_vu_mcp_calls()` requiring `server == "superbrain"`, exact tool names (`prepare_task`, `get_artifact`, `record_outcome`), `error is None`, `status in (None, "completed")`, non-error `ok is True` payloads (`data.served_receipt_id == served_rid` and non-empty `data.resources` on `get_artifact`), and matching `SkillRef` `revision` + `digest` in `get_artifact` and `applied_refs`.
  - Updated `_unlink_pinned_repo_artifact()` (both cleanup and all 9 mid-run `_unlink_pinned_for` calls) plus `_restore_target()` and `_prune_dir()` inside `_cleanup_native_repo_files()` to invoke `verify_repo_baseline_pinned()` inside every `_retry_fs_op` iteration, and added `expected_written_hashes` digest verification in `_restore_target()` so intervening external edits to bootstrap targets fail cleanup safely instead of being overwritten or unlinked (preserving legitimate host updates to `graphify-out/cache/last_query_stamp`).
  - Added caller-owned `journal_state` and `written_hashes` updated before every directory/file mutation in `_apply_native_bootstrap_with_journal()`, and extracted `_merge_journal_recovery_state()` in `_cleanup_native_repo_files()` to union non-empty `repo_baselines`, `created_dirs`, `task_artifacts`, and `entries` across `fallback_journal_doc` and disk JSON.
  - Added `RuntimeError` to `run_m2_rehearsal()`'s native checkout validation handler (outside the `sys.platform != "win32"` guard) so Python 3.11 symlink loops surface as sanitized `NativeTaskSpecError`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `_apply_native_bootstrap_with_journal` syncs `journal_state` (`repo_baselines`, `created_dirs`, `task_artifacts`, `entries`) before `_atomic_write_bytes` and before every file/directory write, and records `written_hashes` before `write_bytes`. |
| 2 | Restore, rollback and migration rewind state | fixed here | `_merge_journal_recovery_state` unions non-empty mappings across `fallback_journal_doc` and on-disk JSON so incomplete (`entries: []`) or truncated disk journals never erase rollback records. |
| 3 | Old binaries, old data, version fences | holds | New optional parameters on `_unlink_pinned_repo_artifact`, `_apply_native_bootstrap_with_journal`, and `_cleanup_native_repo_files` keep defaults backward-compatible; receipt schema `sp4-5-m2-receipt-v1` is unchanged. |
| 4 | Every path to the same invariant | fixed here | Submodule cleanliness runs `_find_ignored_harness_paths` recursively across parent and nested submodules; `_unlink_pinned_for` pins `HEAD`/`HEAD^{tree}`/`root_identity` across all mid-run and cleanup unlink sites. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Per-retry `verify_repo_baseline_pinned` and `expected_written_hashes` checks inside `_retry_fs_op` detect concurrent commits, branch switches, or external bootstrap edits before mutating any file or directory. |
| 6 | Authority, identity and scope | fixed here | `_verify_criterion4_vu_mcp_calls` binds `vu_run` solely to `server == "superbrain"` completed `ok: True` MCP tool calls matching `vu_task`, `vu_deliv`, `s_var_ref` `(skill_id, revision, digest)`, and `served_rid`. |
| 7 | Fail closed at limits and on the unknown | fixed here | `extract_codex_mcp_tool_payload` returns `None` on `error`, non-`completed` `status`, or `isError`/`is_error`; cyclic-symlink `RuntimeError` (Py 3.11) converts to `NativeTaskSpecError` across all checkout resolution/validation callers. |
| 8 | What actually left, and to whom | holds | All `NativeTaskSpecError` rejections exit `2` in `main()` with sanitized `reason=NativeTaskSpecError`, and live native E2E + docs notes preserve `0` secret/private-path leaks. |
| 9 | The world outside the daemon | fixed here | `graphify-out/cache/last_query_stamp` remains excluded from `expected_written_hashes` edit-blocking (while still pinned to root/repo baseline) so legitimate host query stamps still restore/unlink cleanly. |
| 10 | Evidence and oracles | fixed here | Verified on committed `CODE_SHA` `de2c673f9dded2e64e2758f82c2eb0cbf2d71361`: `v10` LF seal `ok: true` before/after, `ruff`/`mypy --strict`/`lint-imports` clean, `#769` behavioral guards + `5/5` killed mutants (`rc=1`), `23 passed` across Py `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `python -O`. |
| 11 | The document agrees with itself | fixed here | Appended `#769` F1-F5 addendum and verification receipts matched directly to code commit `CODE_SHA` `de2c673f9dded2e64e2758f82c2eb0cbf2d71361` (prior to docs-only commit `fa6dd24cda7e531f56824561abfa5ff0959f9d44`) and the 3 `.verification/task9-seal.json` file digests. |

### Verification Summary (`CODE_SHA` `de2c673f9dded2e64e2758f82c2eb0cbf2d71361`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3f97814e` -> `{"ok": true}` (before & after).
- **Changed `.verification/task9-seal.json` Files (strictly `3/334`):**
  - `scripts/_m2_helpers.py`: `sha256:876097f02edef7275545772962592c81c97a8b387a5a659743df48e5672d891f`
  - `scripts/rehearse_m2.py`: `sha256:4d77a4fabf886381169c29a48df6e680839d43a10236a832c61befe712bb843b`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 137.05s (0:02:17)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 137.58s (0:02:17)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 135.12s (0:02:15)`** (`rc=0`)
- **Isolated `#769` Behavioral Guards & Single-Fault Mutants (`5/5` killed `rc=1`):**
  - `ALL #769 GUARDS PASSED`: covers `vu_run` MCP `server`/`error`/`status`/`isError`/`get_artifact`+`record_outcome` payload verification, per-retry baseline drift & external `.mcp.json` edit preservation (plus host `graphify` stamp tolerance), partial-apply `journal_state` & incomplete disk journal merging, ignored `.py` under initialized submodule `src/`, and Py 3.11 `RuntimeError` symlink-loop `NativeTaskSpecError` wrapping.
  - `mutant1_vu_skip_server_check`, `mutant2_cleanup_skip_written_hash`, `mutant3_journal_overwrite_with_disk`, `mutant4_submodule_skip_ignored_py`, `mutant5_run_m2_leak_runtime_error`: **All `5/5` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `Super-brain2` & `shared-agent-brain`):**
  - Verified on committed `CODE_SHA` `de2c673f9dded2e64e2758f82c2eb0cbf2d71361`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=de2c673f9dded2e64e2758f82c2eb0cbf2d71361`, `git_tree=0523ac9e33dbdde167c4edade40d3d5544328917`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#771`, observed on `fa6dd24c`, fixed on `CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30`)

> **Commit Note:** All code changes, tests, mutant kills, and live native E2E runs below were executed on code commit `CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30`; the subsequent `HEAD` commit updates only `docs/notes/2026-12-11-sp4-remed-stream-d.md` (`git diff CODE_SHA..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` is empty).

### Findings Summary (`#771` F1-F3)

1. **F2 (Cleanup Can Still Discard Intervening Edits):** `_restore_target` skipped the digest check when a bootstrap target was deleted externally (`not cur_target.exists()`), blindly exempted `graphify-out/cache/last_query_stamp`, and `_unlink_pinned_repo_artifact` / `_cleanup_native_repo_files` unlinked task artifacts without checking run ownership (`expected_artifact_digests`).
2. **F3 (Malformed Disk Records Can Prevent Journal Finalization):** `_merge_journal_recovery_state()` indexed directly by unchecked `repo_index` / `rel_path` JSON values, raising `TypeError` when disk records contained unhashable `list`/`dict` fields and preventing `fallback_journal_doc` persistence.
3. **F1 (Criterion 4 Call-Site Evidence & `CODE_SHA` Note Clarity):** Prior Criterion 4 mutant only removed the server check rather than proving call-site `vu_run` binding rejection when DB rows are valid, and `#769` addendum needed explicit separation of code commit vs docs-only commit.

### 1. Invariant

Every cleanup mutation must preserve external edits, deletions, and pre-existing unowned artifacts (including `graphify-out/cache/last_query_stamp`), malformed recovery records must never block durable finalization of valid fallback mappings, and Criterion 4 acceptance must reject unbound/mismatched `vu_run` transcripts even when DB delivery/ReadAck rows are valid.

### 2. Sibling Sweep

- **`scripts/rehearse_m2.py`:**
  - Updated `_unlink_pinned_repo_artifact()` with `expected_digest: str | None = None` and `enforce_ownership: bool = False`, failing closed (`NativeTaskSpecError`) on pre-existing unowned files (`expected_digest is None` with `enforce_ownership=True`), non-regular files, or digest mismatches; wired `native_owned_artifact_digests` through `run_m2_rehearsal()`, `_run_m2_rehearsal_inner()`, `_unlink_pinned_for()`, `_record_artifact_ownership()`, `_run_host_artifact_step()` (covering partial artifacts if a host step aborts), and `_cleanup_native_repo_files()`.
  - Updated `_apply_native_bootstrap_with_journal()` to record `written_hashes[(repo_d, rel_p)]` *after* `write_bytes` succeeds and to snapshot initial `written_hashes[(pdir, "graphify-out/cache/last_query_stamp")] = orig_sha`. Removed the `last_query_stamp` exemption from `_restore_target()`, added explicit fail-closed checks when an expected bootstrap target was deleted (`not cur_target.exists()`) or modified outside a run, and updated `_run_host_artifact_step()` to snapshot `last_query_stamp` ONLY across host steps (`a_run`, `bx_run`, `by_run`, `var_run`, `vu_run`, `k_run`) when previously clean and formatted as a valid finite positive float epoch timestamp.
  - Hardened `_merge_journal_recovery_state()` (`_collect_baselines`, `_is_valid_entry`, `_merge_records`) to strictly validate key/field types (`int` not `bool` in `(0, 1)`, non-empty `str`, optional entry types), quarantine malformed disk records in `"quarantined_records"` without `TypeError`, and prevent partial/conflicting disk records from downgrading complete `fallback_journal_doc` mappings.
  - Extracted `_verify_criterion4_vu_invocation_and_receipts()` at the live Criterion 4 call site combining DB receipt lookup, delivery/task binding, `_verify_criterion4_vu_mcp_calls()`, and `verify_m2_read_ack()`.
- **Sibling Check (`scripts/_m2_helpers.py`):** Already closed in `876097f02edef7275545772962592c81c97a8b387a5a659743df48e5672d891f` (unchanged in `#771`).

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | `written_hashes` records target digests only after `write_bytes` succeeds, `_run_host_artifact_step` captures partial host artifacts on abort, and `_merge_journal_recovery_state` preserves `fallback_journal_doc` even with malformed disk JSON. |
| 2 | Restore, rollback and migration rewind state | fixed here | Missing/deleted pre-existing bootstrap targets raise `ValueError` instead of recreating deleted files; malformed/conflicting disk journal records are quarantined without downgrading valid fallback records. |
| 3 | Old binaries, old data, version fences | holds | Additive optional fields (`expected_artifact_digests`, `enforce_ownership`, `quarantined_records`) preserve backward-compatible signatures and `sp4-5-m2-receipt-v1` schema. |
| 4 | Every path to the same invariant | fixed here | All 9 `_unlink_pinned_for` sites and `_cleanup_native_repo_files` enforce run ownership (`native_owned_artifact_digests`), and all 6 native checkout host steps route through `_run_host_artifact_step`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | External edits/deletions to `.mcp.json`, `graphify-out/cache/last_query_stamp`, or `.m2_task_report.json` fail cleanup/unlink safely without clobbering external changes. |
| 6 | Authority, identity and scope | fixed here | Unowned files appearing at `artifact_rel_path` before first host write trigger `NativeTaskSpecError` (`enforce_ownership=True`, `expected_digest=None`); `_verify_criterion4_vu_invocation_and_receipts` proves call-site binding. |
| 7 | Fail closed at limits and on the unknown | fixed here | `_is_valid_entry` rejects `bool`, `list`, `dict`, and invalid `repo_index`/`rel_path` in disk journals; `_restore_target` and `_unlink_pinned_repo_artifact` fail closed on non-file, missing, or digest-drifted targets. |
| 8 | What actually left, and to whom | holds | Quarantined journal diagnostics and native M2 receipts retain `0` private-path or secret leaks. |
| 9 | The world outside the daemon | fixed here | Host `graphify query` timestamp updates to `graphify-out/cache/last_query_stamp` during `run_claude_*` / `run_codex_*` steps are tracked and restored cleanly without blindly exempting external edits. |
| 10 | Evidence and oracles | fixed here | Verified on committed `CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30`: `v10` seal `ok: true`, `ruff`/`mypy --strict`/`lint-imports` clean, `#769`/`#771` behavioral guards + `9/9` killed mutants (`rc=1`, including call-site valid-DB empty-transcript mutant `mutant1b`, missing-file mutant `mutant2b`, artifact-ownership mutant `mutant2c`, and unhashable-journal mutant `mutant3b`), `23 passed` across Py `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `python -O`. |
| 11 | The document agrees with itself | fixed here | Explicitly separates code commit `CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30` from docs-only `HEAD` and records exact hashes for `#771`. |

### Verification Summary (`CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3f97814e` -> `{"ok": true}` (before & after).
- **Changed `.verification/task9-seal.json` Files (strictly `3/334`):**
  - `scripts/_m2_helpers.py`: `sha256:876097f02edef7275545772962592c81c97a8b387a5a659743df48e5672d891f`
  - `scripts/rehearse_m2.py`: `sha256:9144744a4a54109b02099e77992f647046589410dc69ea67bc4d16edbce670de`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 139.36s (0:02:19)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 137.73s (0:02:17)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 134.48s (0:02:14)`** (`rc=0`)
- **Isolated `#769`/`#771` Behavioral Guards & Single-Fault Mutants (`9/9` killed `rc=1`):**
  - `ALL #769/#771 GUARDS PASSED`: covers Criterion 4 call-site DB+transcript binding (`[]`, wrong `revision`, wrong `digest`, `server`/`error`/`status`/`isError`/`get_artifact`+`record_outcome` payloads), deleted pre-existing `.mcp.json` non-recreation, external `.mcp.json` and `last_query_stamp` edit preservation, pre-existing/modified task artifact ownership refusal (`enforce_ownership=True`), per-retry `HEAD`/`HEAD^{tree}` drift refusal, partial-apply `journal_state` & malformed/unhashable disk journal quarantine, ignored `.py` under initialized submodule `src/`, and Py 3.11 `RuntimeError` symlink-loop wrapping.
  - `mutant1_vu_skip_server_check`, `mutant1b_vu_callsite_bypass_with_valid_db`, `mutant2_cleanup_skip_written_hash`, `mutant2b_cleanup_missing_recreate`, `mutant2c_artifact_skip_ownership_unlink`, `mutant3_journal_overwrite_with_disk`, `mutant3b_journal_unhashable_malformed_crash`, `mutant4_submodule_skip_ignored_py`, `mutant5_run_m2_leak_runtime_error`: **All `9/9` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `Super-brain2` & `shared-agent-brain`):**
  - Verified on committed `CODE_SHA` `757ef11edd4a18ce2f9985db93db67fa0654dd30`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=757ef11edd4a18ce2f9985db93db67fa0654dd30`, `git_tree=33e45deabfad81d425ad9ee06b49541601a3ea90`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#773`, observed on `0af1c1d9`, fixed on `CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d`)

> **Commit Note:** All code changes, tests, live call-site mutant kills, and live native E2E runs below were executed on code commit `CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d`; the subsequent `HEAD` commit updates only `docs/notes/2026-12-11-sp4-remed-stream-d.md` (`git diff CODE_SHA..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` is empty).

### Findings Summary (`#773` F1-F3)

1. **F2 (Cleanup Can Delete/Overwrite External Edits in `_run_host_artifact_step`):** `_run_host_artifact_step` adopted artifacts on host exception/nonzero exit and adopted any numeric `last_query_stamp` edit in `finally:` without proving the host executed `graphify`.
2. **F3 (Disk Recovery Data Can Override Known Absent Baseline):** `_merge_journal_recovery_state` treated `pre_existed=False, orig_sha256=None` as incomplete, letting a conflicting disk entry with a string `orig_sha256`/`backup_rel` overwrite fallback's absent record.
3. **F1 (Live Criterion 4 Call-Site Mutation Evidence):** Notes needed verification and exact call-site location + failing assertion when `_verify_criterion4_vu_invocation_and_receipts` is bypassed at the live caller in `scripts/rehearse_m2.py` while DB delivery and `ReadAck` rows remain valid.

### 1. Invariant

Cleanup may record ownership only from succeeded, schema-verified outputs or verified host `graphify` tool calls; fallback records (including `pre_existed=False`) remain authoritative over conflicting disk records; and live Criterion 4 acceptance must fail closed at its production caller when `vu_run`'s transcript is unbound despite valid DB state.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Updated `_build_claude_mcp_cmd()` to pass `--setting-sources local` so user-level `~/.claude/settings.json` hooks/plugins cannot run or touch `graphify-out/cache/last_query_stamp` inside M2 host tasks.
  - Updated `_parse_codex_jsonl()` to extract `"command_executions"` (`command`, `status`, `exit_code`) alongside `mcp_calls` and `agent_messages`.
- **`scripts/rehearse_m2.py`:**
  - Removed blind `except BaseException:` and `returncode != 0` artifact capture from `_run_host_artifact_step()`; updated `_record_artifact_ownership()` to record `owned_artifact_digests` ONLY after `verify_real_task_artifact` confirms `art_res.get("ok") is True`.
  - Replaced `finally:` stamp adoption in `_run_host_artifact_step()` with `_transcript_ran_graphify(res)` + normal `returncode == 0` return + `(rdir / "graphify-out" / "graph.json").exists()` + `t_start - 2.0 <= parsed_ts <= t_end + 2.0` wall-clock window check.
  - Updated `_merge_journal_recovery_state()` with `_is_complete_entry(rec)` treating `pre_existed is False` (`orig_sha256 is None and backup_rel is None`) as complete, so fallback records always win over conflicting disk entries.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | fixed here | Host step aborts/exceptions no longer adopt arbitrary artifacts or timestamps in `finally:`; `_merge_journal_recovery_state` preserves fallback `pre_existed=False` records across partial-apply crashes. |
| 2 | Restore, rollback and migration rewind state | fixed here | `_is_complete_entry` treats `pre_existed=False, orig_sha256=None, backup_rel=None` as authoritative, preventing conflicting disk entries from fabricating backups over absent baselines. |
| 3 | Old binaries, old data, version fences | holds | `_parse_codex_jsonl` adds `"command_executions"` while preserving existing `"thread_id"`, `"mcp_calls"`, and `"agent_messages"` keys. |
| 4 | Every path to the same invariant | fixed here | Both Claude (`tool_uses` `Bash`) and Codex (`command_executions`) host steps route through `_run_host_artifact_step` / `_transcript_ran_graphify`, and `--setting-sources local` blocks external user plugins across Claude steps. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | External timestamp writes or artifacts created during failed/non-graphify host steps are never adopted, so cleanup leaves external edits untouched and fails closed. |
| 6 | Authority, identity and scope | fixed here | Verified live end-to-end Criterion 4 call site (`_run_m2_rehearsal_inner`, `scripts/rehearse_m2.py:3050`, `vu_ok, vu_errs = _verify_criterion4_vu_invocation_and_receipts(...)`) against real daemon/DB + `McpStdioClient`. |
| 7 | Fail closed at limits and on the unknown | fixed here | With valid DB delivery + `ReadAck` + artifact rows and empty `vu_calls=[]`, live Criterion 4 caller fails closed with `AssertionError: Criterion 4 vu_run did not itself return ok prepare_task for task_id=<id>/delivery_id=<id>`, whereas mutating line `3050` lets Criterion 4 silently pass (`mutant1b_live_callsite_skip_verify_criterion4`, `rc=1`). |
| 8 | What actually left, and to whom | holds | Receipts and docs notes preserve `0` private-path or secret leaks. |
| 9 | The world outside the daemon | fixed here | `--setting-sources local` isolates `claude.EXE` from user `~/.claude/settings.json` hooks/plugins; only genuine host-transcript `graphify` runs within `[t_start - 2.0, t_end + 2.0]` update `written_hashes`. |
| 10 | Evidence and oracles | fixed here | Verified on committed `CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d`: `v10` seal `ok: true` before/after, `ruff`/`mypy --strict`/`lint-imports` clean, `10/10` killed mutants (`rc=1`), `23 passed` across Py `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `python -O`. |
| 11 | The document agrees with itself | fixed here | Recorded exact live call-site line (`scripts/rehearse_m2.py:3050`), failing assertion text, `CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d` vs docs-only `HEAD`, and updated file hashes. |

### Verification Summary (`CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3f97814e` -> `{"ok": true}` (before & after).
- **Changed `.verification/task9-seal.json` Files (strictly `3/334`):**
  - `scripts/_m2_helpers.py`: `sha256:29e0f33ad7079de5a9d5631af0aa8f93d3a220d3cd7589261d34cddb354ffbdc`
  - `scripts/rehearse_m2.py`: `sha256:7c525f5bed7389a79567cda48eea876c7185bab89002324f0c5acda384dca42f`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 144.50s (0:02:24)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 139.55s (0:02:19)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 136.98s (0:02:16)`** (`rc=0`)
- **Isolated `#769`/`#771`/`#773` Live Call-Site Probe & Single-Fault Mutants (`10/10` killed `rc=1`):**
  - Live Criterion 4 call-site test (`_run_m2_rehearsal_inner` against real `live_m2_daemon`, `brain.db`, and `McpStdioClient` at `scripts/rehearse_m2.py:3050`): passes Criterion 4 (`REACHED_C5_AFTER_C4`) with bound `vu_calls`, and fails with `AssertionError: Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27342-8f06-79ca-9d31-16bbd9a03b15/delivery_id=01a27342-8f0e-74d1-b879-36172859be70` when `vu_calls=[]` despite valid DB rows; mutating line `3050` to skip `_verify_criterion4_vu_invocation_and_receipts(...)` (`mutant1b_live_callsite_skip_verify_criterion4`) bypasses Criterion 4 and is **Killed (`rc=1`)**.
  - `mutant1_vu_skip_server_check`, `mutant1b_live_callsite_skip_verify_criterion4`, `mutant2_cleanup_skip_written_hash`, `mutant2b_cleanup_missing_recreate`, `mutant2c_artifact_skip_ownership_unlink`, `mutant3_journal_overwrite_with_disk`, `mutant3b_journal_unhashable_malformed_crash`, `mutant3c_fallback_absent_overridden`, `mutant4_submodule_skip_ignored_py`, `mutant5_run_m2_leak_runtime_error`: **All `10/10` Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `Super-brain2` & `shared-agent-brain`):**
  - Verified on committed `CODE_SHA` `006e4f97e965156e1d2f231031472e165ef94e2d`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=006e4f97e965156e1d2f231031472e165ef94e2d`, `git_tree=41164281d427098d159545daaf596961b818a05a`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#778`, observed on `2bcaf4ee`, fixed on `CODE_SHA` `3f8d68ab3927a83882b5b537fbf42cda90045555`)

> **Commit Note:** All code changes, tests, genuine live call-site mutant kills, and live native E2E runs below were executed on code commit `CODE_SHA` `3f8d68ab3927a83882b5b537fbf42cda90045555`; the subsequent `HEAD` commit updates only `docs/notes/2026-12-11-sp4-remed-stream-d.md` (`git diff CODE_SHA..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` is empty).

### Findings Summary (`#778` F1-F2)

1. **F2 (`scripts/rehearse_m2.py` — `_transcript_ran_graphify` / `last_query_stamp` ownership):** `_transcript_ran_graphify` matched any `"graphify"` substring (`echo graphify`, `grep graphify`) and ignored command exit status (`exit_code` / `is_error`), and the single-writer boundary for `last_query_stamp` during the host subprocess window needed explicit statement.
2. **F1 (Stage-2 mutation evidence for `mutant1b_live_callsite_skip_verify_criterion4`):** Notes needed the exact failing test name and assertion/traceback line from `mutant1b` showing the unbound invocation bypassing Criterion 4 to Criterion 5 while DB delivery/`ReadAck` rows are valid.

### 1. Invariant

Cleanup may attribute `graphify-out/cache/last_query_stamp` updates to the rehearsal only from an actual zero-exit `graphify (query|path|explain|update)` CLI invocation under a single-writer checkout boundary during `[t_start, t_end]`, and `mutant1b` evidence must prove failure at the bypassed live Criterion 4 call site reaching Criterion 5.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Updated `_parse_claude_stream_json()` to forward `"id": tu.get("id")` on every parsed `tool_uses` entry so Claude `Bash` calls join accurately to their `tool_results` by `tool_use_id`.
- **`scripts/rehearse_m2.py`:**
  - Extracted `_command_invokes_graphify()` and promoted `_transcript_ran_graphify()` to module scope (`_SHELL_WRAPPER_RE` + `_GRAPHIFY_CLI_SEGMENT_RE`), supporting real Windows `pwsh`/`powershell`/`cmd`/`bash` wrappers, quoted paths, PowerShell `&`, and `VAR=val` prefixes while rejecting `echo`/`grep`/`#` substrings and requiring `is_error is False` + matching `tool_result` (Claude) or `exit_code == 0` + `status in (None, "completed")` (Codex).
  - Updated native `a_prompt` and `b_x_prompt` on `repo_x` to instruct `"Do not run graphify"` so clean repo inspection avoids touching `last_query_stamp`.

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | Nonzero/aborted host steps never satisfy `_transcript_ran_graphify`, preserving pre-step `written_hashes` cleanly. |
| 2 | Restore, rollback and migration rewind state | holds | Only clean pre-existing/absent stamps updated by verified zero-exit `graphify` CLI runs are restored; external edits or deletions fail cleanup safely. |
| 3 | Old binaries, old data, version fences | holds | `_parse_claude_stream_json` adds `"id"` without altering existing keys; `_transcript_ran_graphify` accepts legacy absent-`status` completed records only when `exit_code == 0`. |
| 4 | Every path to the same invariant | fixed here | Both Claude (`Bash` + `tool_use_id`/`is_error=False`) and Codex (`command_executions` `exit_code == 0` + `status in (None, "completed")`) enforce `_command_invokes_graphify`. |
| 5 | Concurrency, shutdown and cutoffs | fixed here | Explicit single-writer OS checkout boundary: `last_query_stamp` adoption across `[t_start - 2.0, t_end + 2.0]` assumes no concurrent external writer editing `last_query_stamp` inside that host subprocess window. |
| 6 | Authority, identity and scope | fixed here | Substrings (`echo graphify`, `grep graphify`, comments) and failed commands (`is_error=True`, missing `tool_result`, `exit_code != 0`, `status="failed"`) are rejected; attribution explicitly bounded by single-writer host execution window. |
| 7 | Fail closed at limits and on the unknown | fixed here | Unwrapped/malformed shell commands, missing `tool_use_id` / `tool_result`, and unknown non-zero exit codes all return `False` from `_transcript_ran_graphify`. |
| 8 | What actually left, and to whom | holds | Receipts and addendum retain `0` private-path or secret leaks. |
| 9 | The world outside the daemon | fixed here | Handled real Windows `pwsh`/`powershell`/`cmd` shell wrappers + `--setting-sources local`, instructed `a_prompt`/`b_x_prompt` not to run `graphify`, and stated single-writer checkout boundary explicitly. |
| 10 | Evidence and oracles | fixed here | Fixed `run_mutant_checks()` to copy `docs/notes/sp4-0-receipts` into the mutant tempdir so `mutant1b_live_callsite_skip_verify_criterion4` runs through O9 + Criteria 1-3 + bypassed Criterion 4 (`scripts/rehearse_m2.py:3108`), proving `test_finding1_live_callsite_through_rehearse_inner` fails specifically with `AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)` (`11/11` mutants killed `rc=1`). |
| 11 | The document agrees with itself | fixed here | Documented single-writer boundary across Lenses 5/6/9/11, quoted exact `mutant1b` test + assertion (`scripts/rehearse_m2.py:3108`), and separated `CODE_SHA` `3f8d68ab3927a83882b5b537fbf42cda90045555` from docs-only `HEAD`. |

### Verification Summary (`CODE_SHA` `3f8d68ab3927a83882b5b537fbf42cda90045555`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3f97814e` -> `{"ok": true}` (before & after).
- **Changed `.verification/task9-seal.json` Files (strictly `3/334`):**
  - `scripts/_m2_helpers.py`: `sha256:446d450d4da592d9286e519ae837aec93df749e81c158ea9aca627cce678f66b`
  - `scripts/rehearse_m2.py`: `sha256:11fe5700c17a426a33413cfc9d805af9979ece2e70f2447866127276aad842a2`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 180.27s (0:03:00)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 172.47s (0:02:52)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 166.39s (0:02:46)`** (`rc=0`)
- **Isolated `#769`/`#771`/`#773`/`#778` Live Call-Site Probe & Single-Fault Mutants (`11/11` killed `rc=1`):**
  - Unmodified Criterion 4 call-site (`test_finding1_live_callsite_through_rehearse_inner`, `scripts/rehearse_m2.py:3108` `vu_ok, vu_errs = _verify_criterion4_vu_invocation_and_receipts(...)`): bound `vu_calls` reaches Criterion 5 (`REACHED_C5_AFTER_C4`), while empty `vu_calls=[]` with valid DB rows fails with `AssertionError: Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a2736f-f578-7c2f-86f5-cbcca79ace28/delivery_id=01a2736f-f581-733f-8770-e44a7e0fee8b`.
  - `mutant1b_live_callsite_skip_verify_criterion4` (skipping `_verify_criterion4_vu_invocation_and_receipts` at `scripts/rehearse_m2.py:3108`): **Killed (`rc=1`)** in `test_finding1_live_callsite_through_rehearse_inner` (`MUTANT1B_STDERR_TAIL`: `raise AssertionError( | f"Bypassed live Criterion 4 call site to Criterion 5 ({exc})" | ) from exc | AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Remaining `10/10` mutants (`mutant1_vu_skip_server_check`, `mutant2_cleanup_skip_written_hash`, `mutant2b_cleanup_missing_recreate`, `mutant2c_artifact_skip_ownership_unlink`, `mutant2d_graphify_echo_or_failed_cmd_adopted`, `mutant3_journal_overwrite_with_disk`, `mutant3b_journal_unhashable_malformed_crash`, `mutant3c_fallback_absent_overridden`, `mutant4_submodule_skip_ignored_py`, `mutant5_run_m2_leak_runtime_error`): **All Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `Super-brain2` & `shared-agent-brain`):**
  - Verified on committed `CODE_SHA` `3f8d68ab3927a83882b5b537fbf42cda90045555`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=3f8d68ab3927a83882b5b537fbf42cda90045555`, `git_tree=701142d3a3960a25fb969e7b1bd6b12d12690db1`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

## Stage-2 Codex F16 Reopen Remediation Addendum (`#786`, observed on `bb2a557a`, fixed on `CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`)

> **Commit Note:** All code changes, tests, genuine live call-site mutant kills, and live native E2E runs below were executed on code commit `CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`; the subsequent `HEAD` commit updates only `docs/notes/2026-12-11-sp4-remed-stream-d.md` (`git diff CODE_SHA..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` is empty).

### Findings Summary (`#786` F2)

1. **F2 (`scripts/rehearse_m2.py` — `_command_invokes_graphify` / `_transcript_ran_graphify` Chained/Masked Shell Commands & Missing `is_error`):** `_command_invokes_graphify` split commands on shell separators (allowing `false && graphify query example; true` and `graphify query x; true`), `_parse_claude_stream_json` coerced missing/`None` `is_error` via `bool(...)`, and Codex `status in (None, "completed")` permitted absent `status`.

### 1. Invariant

`last_query_stamp` adoption requires a single direct `graphify (query|path|explain|update)` command (after at most one outer shell wrapper) with zero unquoted chaining/control operators and explicit non-error status (`is_error is False` for Claude, `exit_code == 0` and `status == "completed"` for Codex), under the documented single-writer checkout boundary during `[t_start, t_end]`.

### 2. Sibling Sweep

- **`scripts/_m2_helpers.py`:**
  - Updated `_extract_claude_stream_event_fields()` (`tool_results`) and `_parse_claude_stream_json()` (`tool_results`) to preserve `block.get("is_error")` verbatim instead of coercing missing/`None` to `False` via `bool(...)`. Checked all sibling callers (`_ArmKillOnPrepareStream`: `not block.get("is_error")`, `run_claude_kill_mid_task`: `r.get("is_error")`) — both preserve exact semantics.
- **`scripts/rehearse_m2.py`:**
  - Added `_has_unquoted_shell_control()` tracking single/double quotes and backslash escapes to reject any unquoted `;`, `|`, `&`, `<`, `>`, `` ` ``, `\r`, `\n`, `(`, `)`, `$(` (including `$()`/`\`` inside double quotes), unquoted `#` comments, or unbalanced quotes, while still allowing quoted punctuation inside query strings.
  - Updated `_command_invokes_graphify()` to strip at most one outer shell wrapper (`pwsh`/`powershell`/`cmd`/`bash`/`sh`), remove at most one leading PowerShell `& `, match `_GRAPHIFY_CLI_SEGMENT_RE` against the whole body without splitting on separators, and reject when `_has_unquoted_shell_control(body)` is True.
  - Tightened `_transcript_ran_graphify()` to enforce `tr.get("is_error") is False` (Claude) and `ce.get("exit_code") == 0 and ce.get("status") == "completed"` (Codex).

### 3. Lens Table (All 11 Lenses Checked)

| # | Lens | Status | Reason / Verification |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | holds | Aborted/masked commands fail `_transcript_ran_graphify`, leaving pre-step `written_hashes` intact. |
| 2 | Restore, rollback and migration rewind state | holds | Only clean pre-existing/absent stamps updated by verified single-command zero-exit `graphify` CLI runs are restored; external edits/deletions still fail cleanup safely. |
| 3 | Old binaries, old data, version fences | fixed here | Rejected absent `status=None` on Codex `command_execution` and missing/`None` `is_error` on Claude `tool_result` (no legacy `None` coercion). |
| 4 | Every path to the same invariant | fixed here | Both Claude (`_extract_claude_stream_event_fields` -> `_parse_claude_stream_json` -> `tr.get("is_error") is False`) and Codex (`ce.get("exit_code") == 0 and ce.get("status") == "completed"`) share `_command_invokes_graphify` / `_has_unquoted_shell_control`. |
| 5 | Concurrency, shutdown and cutoffs | holds | Documented single-writer OS checkout boundary holds during `[t_start - 2.0, t_end + 2.0]` host subprocess window; unquoted background `&` and subshells are rejected. |
| 6 | Authority, identity and scope | fixed here | Eliminates masked conditional/sequential command spoofing (`false && graphify ...; true`, `graphify ...; true`, `graphify ... | cat`, inline `#` comments, unclosed quotes). |
| 7 | Fail closed at limits and on the unknown | fixed here | Missing/`None` `is_error`, missing/`None` `status`, unbalanced quotes, and unquoted shell operators all return `False` from `_transcript_ran_graphify`. |
| 8 | What actually left, and to whom | holds | Native M2 receipts and docs addendum preserve `0` private-path or secret leaks. |
| 9 | The world outside the daemon | fixed here | Supports Windows `powershell`/`pwsh -NoLogo -NoProfile -NonInteractive -Command "& '...\graphify.exe' query '...'"` and quoted query punctuation while failing closed on nested wrappers or chained shell commands. |
| 10 | Evidence and oracles | fixed here | Verified on committed `CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`: `v10` seal `ok: true` before/after, `ruff`/`mypy --strict`/`lint-imports` clean, Test `2f` covering all `#786` variants + `11/11` killed mutants (`rc=1`), `23 passed` across Py `3.14.3`, `3.14.3 -O`, and `3.11.9`, and live Windows `--mode native --owner-approved` E2E under `python -O`. |
| 11 | The document agrees with itself | fixed here | Added `#786` addendum matched directly to committed `CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`, exact live Criterion 4 call-site line `scripts/rehearse_m2.py:3141`, and exact `.verification/task9-seal.json` file digests. |

### Verification Summary (`CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`)

- **Test Seal (`v10` Scratch Seal, `tests/` + `pyproject.toml`, `314` files):** `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3f97814e` -> `{"ok": true}` (before & after).
- **Changed `.verification/task9-seal.json` Files (strictly `3/334`):**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:7cfdc3830c60f399a6e784dd13bcd76c74ea19fd89fb2bbffc9f1fe88f958d5a`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 146.39s (0:02:26)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 142.26s (0:02:22)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 132.94s (0:02:12)`** (`rc=0`)
- **Isolated `#769`/`#771`/`#773`/`#778`/`#786` Live Call-Site Probe & Single-Fault Mutants (`11/11` killed `rc=1`):**
  - Unmodified Criterion 4 call-site (`test_finding1_live_callsite_through_rehearse_inner`, `scripts/rehearse_m2.py:3141` `vu_ok, vu_errs = _verify_criterion4_vu_invocation_and_receipts(...)`): bound `vu_calls` reaches Criterion 5 (`REACHED_C5_AFTER_C4`), while empty `vu_calls=[]` with valid DB rows fails with `AssertionError: Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27387-dd30-7d51-890e-0caf126b0954/delivery_id=01a27387-dd39-73fe-b65e-e6f6cbeea0a5`.
  - `mutant1b_live_callsite_skip_verify_criterion4` (skipping `_verify_criterion4_vu_invocation_and_receipts` at `scripts/rehearse_m2.py:3141`): **Killed (`rc=1`)** in `test_finding1_live_callsite_through_rehearse_inner` (`MUTANT1B_STDERR_TAIL`: `raise AssertionError( | f"Bypassed live Criterion 4 call site to Criterion 5 ({exc})" | ) from exc | AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#786`): proves quoted separators inside query string (`True`), rejects missing/`None` `is_error` in `_parse_claude_stream_json`, rejects absent/`"failed"` Codex `status`, rejects `false && graphify query example; true`, `graphify query x; true`, `graphify query x | cat`, `graphify query x # inline comment`, and `graphify query $(whoami)`.
  - Remaining `10/10` mutants (`mutant1_vu_skip_server_check`, `mutant2_cleanup_skip_written_hash`, `mutant2b_cleanup_missing_recreate`, `mutant2c_artifact_skip_ownership_unlink`, `mutant2d_graphify_echo_or_failed_cmd_adopted`, `mutant3_journal_overwrite_with_disk`, `mutant3b_journal_unhashable_malformed_crash`, `mutant3c_fallback_absent_overridden`, `mutant4_submodule_skip_ignored_py`, `mutant5_run_m2_leak_runtime_error`): **All Killed (`rc=1`)**.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, temp clones of `Super-brain2` & `shared-agent-brain`):**
  - Verified on committed `CODE_SHA` `19189ea42df578192c8114056b67b32f649866a7`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=19189ea42df578192c8114056b67b32f649866a7`, `git_tree=65867f27b01fb59e87a8792e88fdfa9e2c096173`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#789` Remediation Addendum (2026-12-14)

Remediates the two Important findings observed on `39bc2234` (`@sp4-codex` `#789`); fixed and verified on `CODE_SHA=064b6b55a8fb1f07ef46f8d258e2f78445706b13`.

#### Finding 1 (`#789`): Shell-independent `graphify` invocation parsing (`scripts/rehearse_m2.py`)
1. **Invariant.** Command-evidence validation must reject shell control syntax, metacharacters, and unbalanced quotes under the union of supported host-shell lexers rather than assuming one shell's backslash-escaping rules.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_has_disallowed_shell_syntax`, `_SHELL_METACHARACTERS`, `_SHELL_WRAPPER_RE`, `_command_invokes_graphify`): **fixed here** — replaced `_has_unquoted_shell_control`'s bash-style `\"` escape heuristic with unconditional rejection of `_SHELL_METACHARACTERS = frozenset(";|&$`<>#\r\n(){}%!^")` and ASCII control chars (`ord(ch) < 32 and ch != "\t"` or `ord(ch) == 127`) anywhere in `body` plus naive balanced-quote tracking; restricted leading `& ` call-operator stripping to `pwsh`/`powershell` wrapper executables only (`(?P<exe>...)`).
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py` (`subprocess.run` / `Popen`): checked via `rg -n "subprocess|shell="`; all invocations pass argv lists directly with default `shell=False` (**holds**).
   - `scripts/rehearse_m2.py` (`_GRAPHIFY_CLI_SEGMENT_RE`): anchored to single `graphify (query|path|explain|update)` segment; combined with unconditional metacharacter rejection (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — pure command-string predicate with no durable state transitions.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store/revision state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — harness transcript validation only.
   - Lens 4 (Every path to the same invariant): `holds` — both Claude `Bash` `tool_uses` and Codex `command_executions` route through `_command_invokes_graphify`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous in-memory string check.
   - Lens 6 (Authority, identity and scope): `holds` — unwrapping `& ` call operator is restricted to explicit `pwsh`/`powershell` wrapper executables, and shell chaining/subshells cannot smuggle a passing side command.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — rejects all cross-shell metacharacters (`;`, `|`, `&`, `$`, `` ` ``, `<`, `>`, `#`, `\r`, `\n`, `(`, `)`, `{`, `}`, `%`, `!`, `^`), control chars, and unbalanced quotes fail-closed.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — does not rely on bash-specific `\"` quoting rules against PowerShell (`\"` + `; ... #`) or `cmd.exe` (`'...'`, `%VAR%`, `^`, `!VAR!`).
   - Lens 10 (Evidence and oracles): `fixed here` — positive controls (`graphify query "check_x"`, `'check_x'`, `"how does auth_token work?"`, `bash -lc 'graphify query "check_x"'`, PowerShell wrapper) pass while adversarial `pwsh`/`cmd.exe`/`bash` injections fail; killed isolated mutant `mutant2e_shell_escape_metachar` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings, comments, and earlier stream-d remediation notes match the strict cross-shell check.

#### Finding 2 (`#789`): Exact integer zero checks (`scripts/rehearse_m2.py`)
1. **Invariant.** External numeric status or count fields checked against zero must verify exact integer type (`isinstance(val, int) and not isinstance(val, bool) and val == 0`) so booleans, floats, and strings cannot coerce as zero.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_is_zero_int`, `_transcript_ran_graphify` `command_executions.exit_code` and `res.get("returncode")`, `verify_m2_read_ack` `usage.get("local_file_excluded")`): **fixed here** — extracted shared `_is_zero_int` helper and applied it to Codex `ce.get("exit_code")`, transcript `res.get("returncode")`, and sibling `usage.get("local_file_excluded")` in `verify_m2_read_ack`.
   - `scripts/rehearse_m2.py` (`verify_m2_read_ack` `revision_epoch` / `revision`, `applied_events` `revision_epoch` / `revision`): already guarded with `type(...) is not int` (**holds**).
   - `scripts/rehearse_m2.py` (`a_run["returncode"]`, `bx_run["returncode"]`, `by_run["returncode"]`, `ctrl_run["returncode"]`, `var_run["returncode"]`, `vu_run["returncode"]`, `proc.returncode`): populated directly from stdlib `subprocess.CompletedProcess.returncode` / `Popen.returncode` (`int`), and `wcnt == 0` comes from `SQLite` `COUNT(*)` (`int`) (**holds**).
   - `scripts/_m2_helpers.py` (`_parse_codex_jsonl` `item.get("exit_code")`): preserves raw JSON value without coercion so `_is_zero_int` in `_transcript_ran_graphify` rejects `False`/`0.0`/`"0"`/**holds**.
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless validation helper.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no snapshot/revision state modified.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — in-memory predicate only.
   - Lens 4 (Every path to the same invariant): `fixed here` — `_is_zero_int` enforces the same rule on `exit_code`, `returncode`, and sibling `local_file_excluded` in `verify_m2_read_ack`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous check.
   - Lens 6 (Authority, identity and scope): `holds` — coerced `bool`/`float`/`str` status fields cannot masquerade as authoritative exit/exclusion success.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — `False`, `0.0`, `"0"`, `None`, and nonzero ints all fail closed.
   - Lens 8 (What actually left, and to whom): `not applicable` — internal predicate only.
   - Lens 9 (The world outside the daemon): `holds` — external JSON emitted by Codex CLI or untrusted usage payloads cannot exploit Python `False == 0` / `0.0 == 0` truthiness.
   - Lens 10 (Evidence and oracles): `fixed here` — verified integer `0` passes while `False`, `0.0`, `"0"`, `None`, and `1` fail across both `_transcript_ran_graphify` and `verify_m2_read_ack`; killed isolated mutant `mutant2f_codex_exit_code_bool_float` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — consistent with all existing `type(...) is not int` invariants in `verify_m2_read_ack`.

#### Verification Receipts on Final Code Commit (`CODE_SHA=064b6b55a8fb1f07ef46f8d258e2f78445706b13`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `064b6b55a8fb1f07ef46f8d258e2f78445706b13`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:1fdb7ddd84fe5ffefc29fcc5b666a17a38c8f689cf67907dcda32e4ec7d0a46b`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 179.08s (0:02:59)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 180.72s (0:03:00)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 176.51s (0:02:56)`** (`rc=0`)
- **Isolated `#769`–`#789` Live Call-Site Probe & Single-Fault Mutants (`13/13` killed `rc=1`, `8m09s`):**
  - Unmodified Criterion 4 call-site (`scripts/rehearse_m2.py` `_verify_criterion4_vu_invocation_and_receipts`): `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a2739f-8a54-787e-b716-94b4a0d2a5fd/delivery_id=01a2739f-8a5d-7f12-92bf-5e7791db1349`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#789`): passes valid positive controls (`graphify query "check_x"`, `'check_x'`, `"how does auth_token work?"`, `bash -lc 'graphify query "check_x"'`, PowerShell wrapper), rejects `graphify query "x\"; Write-Output ok; #"`, `pwsh -Command "graphify query \"x\"; Write-Output ok; #"`, `cmd.exe /c graphify query 'check_x' & calc`, `cmd.exe /c graphify query "%COMSPEC%"`, `pwsh -Command "graphify query `whoami`"`, rejects `False`/`0.0`/`"0"`/`None`/`1` for Codex `exit_code`, transcript `returncode`, and `verify_m2_read_ack` `local_file_excluded`.
  - All `13/13` mutants killed (`rc=1`), including new `#789` mutants `mutant2e_shell_escape_metachar` and `mutant2f_codex_exit_code_bool_float`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `3m53s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `064b6b55a8fb1f07ef46f8d258e2f78445706b13`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=064b6b55a8fb1f07ef46f8d258e2f78445706b13`, `git_tree=ab310bb0174c8aa5bbe2b5916cad105477901668`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#793` Remediation Addendum (2026-12-14)

Remediates the sole Important finding observed on `9f7c83ea` (`@sp4-codex` `#793`); fixed and verified on `CODE_SHA=aced3fd8fc8f0f6c1c45b45d898cb585668951b3`.

#### Finding 1 (`#793`): Strict shell-wrapper parsing by exact executable stem and single command switch (`scripts/rehearse_m2.py`)
1. **Invariant.** Wrapper command unwrapping must identify a shell strictly by its executable stem and advance strictly through known non-command flags up to the first command switch, enforcing that shell's exact script-argument semantics rather than arbitrary prefix matching or path substring checks.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_unwrap_shell_command`, `_split_leading_token`, `_is_single_outer_quoted`, `_command_invokes_graphify`): **fixed here** — replaced `_SHELL_WRAPPER_RE` and `"pwsh" in exe_lower` substring check with deterministic token/flag parsing keyed on exact `shell_stem` (`{"pwsh", "powershell"}`, `{"bash", "sh"}`, `{"cmd"}`). Unrecognized wrappers return `body` unchanged; POSIX (`bash`/`sh`) accepts only `_POSIX_NOARG_FLAGS` up to the first `-c`/`-lc`/combined-single-letter-ending-in-`c` switch and requires a single outer-quoted script (`_is_single_outer_quoted`); PowerShell (`pwsh`/`powershell`) accepts only `_PWSH_NOARG_FLAGS` / `-ExecutionPolicy <policy>` up to the first `-Command`/`-c` switch and is the only wrapper stripping leading `& `; `cmd` accepts only `_CMD_NOARG_FLAGS` up to the first `/c` switch.
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: searched all occurrences of `pwsh|powershell|bash|cmd` via `rg -n`; no other shell-wrapper unwrapper exists (`_build_claude_mcp_cmd`, `_run_codex`, and `AUTHORITY_ASK_COMMANDS` use direct argv lists or probe fixture constants) (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless command-string parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store/revision state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — harness transcript validation only.
   - Lens 4 (Every path to the same invariant): `holds` — both Claude `Bash` `tool_uses` and Codex `command_executions` invoke `_command_invokes_graphify` -> `_unwrap_shell_command`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `holds` — simplified away the regex wrapper pattern (`_SHELL_WRAPPER_RE`) after repeated regex findings in favor of an explicit flag/stem state machine.
   - Lens 6 (Authority, identity and scope): `fixed here` — executable identity checked by exact stem (`exe_name.removesuffix(".exe")`), never parent-directory or executable-prefix substrings (`"/tmp/pwsh/bash"`, `"not-bash.exe"`).
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — unknown flags, repeated switches (`bash -c true -c ...`, `pwsh -Command true -Command ...`, `cmd /c true /c ...`), and unquoted or multi-token `bash -c` scripts (`bash -c 'graphify' query x`, `bash -c 'graphify query x' 'y'`) all fail closed (`None` -> `False`).
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — honors POSIX `sh`/`bash -c <script> [$0 ...]` single-script-argument rules, PowerShell `&` call operator / single outer-quoted `-Command`, and `cmd.exe /c` switch behavior without conflating them.
   - Lens 10 (Evidence and oracles): `fixed here` — positive controls (`"/tmp/pwsh/bash" -lc 'graphify query "check_x"'`, `cmd.exe /d /s /c "graphify query 'check_x'"`, `pwsh -NoProfile -ExecutionPolicy Bypass -Command "& 'graphify.exe' query 'check_x'"`) pass while all `#793` adversarial wrappers fail; killed `15/15` isolated mutants (`mutant2g_pwsh_parent_dir_bypass` & `mutant2h_bash_single_quoted_script_bypass`, `rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docs/notes and docstrings reflect exact executable-stem wrapper unwrapping across `scripts/rehearse_m2.py`.

#### Verification Receipts on Final Code Commit (`CODE_SHA=aced3fd8fc8f0f6c1c45b45d898cb585668951b3`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `aced3fd8fc8f0f6c1c45b45d898cb585668951b3`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:cc7d5e93c1ba08bedfe46921b8cdc3639b7b5719fd920cb8f9cb99df08bb33fd`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 178.06s (0:02:58)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 181.84s (0:03:01)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 171.64s (0:02:51)`** (`rc=0`)
- **Isolated `#769`–`#793` Live Call-Site Probe & Single-Fault Mutants (`15/15` killed `rc=1`, `6m15s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a273ba-8184-71f0-a3be-e7f6504d12a2/delivery_id=01a273ba-818c-7eb3-80d0-b9b013ec9b62`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#793`): positive controls (`"/tmp/pwsh/bash" -lc 'graphify query "check_x"'`, `cmd.exe /d /s /c "graphify query 'check_x'"`, `pwsh -NoProfile -ExecutionPolicy Bypass -Command "& 'graphify.exe' query 'check_x'"`) pass; rejects `bash -c true -c 'graphify query x'`, `bash -c 'true' -c 'graphify query x'`, `bash -c 'graphify' query x`, `bash -c 'graphify query' 'x'`, `bash -c 'graphify query x' 'y'`, `bash -c "graphify query" "x"`, `pwsh -Command true -Command "graphify query x"`, `pwsh -NoProfile -Command "graphify" query x`, `cmd.exe /c true /c "graphify query x"`, `"/tmp/pwsh/bash" -c "& graphify query x"`, `"not-bash.exe" -c 'graphify query x'`.
  - All `15/15` mutants killed (`rc=1`), including `#793` mutants `mutant2g_pwsh_parent_dir_bypass` and `mutant2h_bash_single_quoted_script_bypass`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `4m03s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `aced3fd8fc8f0f6c1c45b45d898cb585668951b3`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=aced3fd8fc8f0f6c1c45b45d898cb585668951b3`, `git_tree=020046aee4460b25aacf34bc4df8c3544122e1c7`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#797` / `#800` Remediation Addendum (2026-12-14)

Remediates the two Important findings observed on `a1519bc5` (`@sp4-codex` `#797`), plus `@coordinator` revival & refinements `#800` issued against the same `a1519bc5` baseline (`eb4358ec` intermediate code commit superseded prior to resubmission); fixed and verified on `CODE_SHA=59a7980e8742824e1380973b1ba34adb5be7c95e`.

#### Finding 1 (`#797`): Platform-accurate wrapper executable basename, separator, and case semantics (`scripts/rehearse_m2.py`)
1. **Invariant.** Executable identity during shell-wrapper unwrapping must apply the target platform's path separators, case sensitivity, `.exe` rules, and allowed-shell set rather than collapsing POSIX paths to Windows rules.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_unwrap_shell_command`, `_POSIX_ALLOWED_WRAPPERS`): **fixed here** — parameterized `is_windows: bool | None = None` (default `os.name == "nt"`). On Windows (`win=True`), uses `ntpath.basename(raw_exe).lower()`, optional `.exe` strip, and `_ALL_SHELL_WRAPPERS`; on POSIX (`win=False`), rejects any `\` in `raw_exe` fail-closed (`None`), extracts basename with `posixpath.basename(raw_exe)` preserving exact case, and restricts wrappers strictly to `{"bash", "sh", "pwsh"}` (never `.exe`, never `cmd`, never `Bash`).
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: checked remaining path/basename uses; no other shell-wrapper executable resolver exists (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — pure string parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store/revision state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript verification only.
   - Lens 4 (Every path to the same invariant): `holds` — both Claude `Bash` and Codex `command_executions` invoke `_command_invokes_graphify` -> `_unwrap_shell_command`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous predicate.
   - Lens 6 (Authority, identity and scope): `fixed here` — POSIX `'/tmp/not\bash'`, `/bin/Bash`, `/bin/BASH`, `/bin/bash.exe`, and `cmd` all fail closed instead of inheriting `bash`/`cmd` wrapper trust.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — backslash in POSIX wrapper path or unrecognized case/extension fails closed.
   - Lens 8 (What actually left, and to whom): `not applicable` — local transcript check only.
   - Lens 9 (The world outside the daemon): `fixed here` — matches real Windows (`ntpath`, case-insensitive `.exe`) vs POSIX (`posixpath`, case-sensitive, literal `\`) loader semantics.
   - Lens 10 (Evidence and oracles): `fixed here` — verified both `is_windows=False` and patched `os.name="posix"` accept `/bin/bash` and `/usr/bin/pwsh` while rejecting `'/tmp/not\bash'`, `Bash`, `BASH`, `bash.exe`, and `cmd`; killed isolated mutant `mutant2i_posix_backslash_or_case_exe` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and stream-d notes match `ntpath`/`posixpath` platform separation.

#### Finding 2 (`#797`): Upfront control-character/newline rejection and `cmd.exe` double-quote-only unwrapping (`scripts/rehearse_m2.py`)
1. **Invariant.** Command-evidence validation must reject control characters and line terminators before tokenizing shell switches, and unwrapping must never strip quotes a shell treats as literal characters.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_has_control_or_newline`, `_unwrap_shell_command`, `_command_invokes_graphify`, `_has_disallowed_shell_syntax`): **fixed here** — `_has_control_or_newline` rejects all ASCII control characters `ord(ch) < 32 or ord(ch) == 127` (`\r`, `\n`, `\t`, `\v`, `\f`, `\x00`) upfront at the top of BOTH `_command_invokes_graphify` and `_unwrap_shell_command` before `_split_leading_token`; `cmd` unwrapping checks `inner.startswith('"') and _is_single_outer_quoted(inner)` so single quotes `'...'` are never stripped on `cmd.exe`.
   - `scripts/rehearse_m2.py` (`_POSIX_SHELLS`, `_PWSH_SHELLS`): both respect their shell's quote types (`'` / `"`), checked (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — pure validator.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no state persisted.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — stateless parser.
   - Lens 4 (Every path to the same invariant): `fixed here` — control chars rejected at entry to both `_command_invokes_graphify` and `_unwrap_shell_command`, across both Claude and Codex transcript records.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous helper.
   - Lens 6 (Authority, identity and scope): `holds` — newlines/tabs cannot smuggle an unused argument after a newline-terminated shell command.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — any `ord(ch) < 32` or `ord(ch) == 127` or `cmd /c '...'` fails closed immediately.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — `cmd.exe` treats single quotes literally (`cmd.exe /c 'graphify query x'` fails) and shell commands end at `\r`/`\n`.
   - Lens 10 (Evidence and oracles): `fixed here` — verified `bash -c\n'...'`, `bash -c\t'...'`, `bash -c\x00'...'`, `pwsh -Command\r\n"..."`, and `cmd.exe /c 'graphify query x'` fail across both Claude and Codex paths while `cmd.exe /c "graphify query x"` and `cmd.exe /c graphify query x` pass; killed `mutant2j_cmd_single_quote_or_raw_newline` & `mutant2k_unwrap_allow_tab_control` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes consistently state zero control-char tolerance and `cmd` `"`-only unwrapping.

#### Verification Receipts on Final Code Commit (`CODE_SHA=59a7980e8742824e1380973b1ba34adb5be7c95e`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `59a7980e8742824e1380973b1ba34adb5be7c95e`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:094b0251632720859f038876f0d745d88620e0634d64ee526c4a789a4f87c88a`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 168.70s (0:02:48)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 163.74s (0:02:43)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 149.64s (0:02:29)`** (`rc=0`)
- **Isolated `#769`–`#800` Live Call-Site Probe & Single-Fault Mutants (`18/18` killed `rc=1`, `8m44s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a273ed-bb04-72b6-8fcf-2565830a1217/delivery_id=01a273ed-bb0e-7ebe-a80b-95317af7898c`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#797`/`#800`): passes `cmd.exe /d /s /c "graphify query 'check_x'"`, POSIX `/bin/bash`, `/usr/bin/pwsh`; rejects `bash -c\t'...'`, `bash -c\x00'...'`, `pwsh -Command\r\n"..."`, `cmd.exe /c 'graphify query x'` (both transcript paths), POSIX `'/tmp/not\bash'`, `/bin/BASH`, `/bin/Bash`, `/bin/bash.exe`, and POSIX `cmd`.
  - All `18/18` mutants killed (`rc=1`), including `#797`/`#800` mutants `mutant2i_posix_backslash_or_case_exe`, `mutant2j_cmd_single_quote_or_raw_newline`, and `mutant2k_unwrap_allow_tab_control`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `3m54s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `59a7980e8742824e1380973b1ba34adb5be7c95e`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=59a7980e8742824e1380973b1ba34adb5be7c95e`, `git_tree=75af77554331afba04884f5387ddfbac102b7f57`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#803` Remediation Addendum (2026-12-14)

Remediates the two Important findings observed on `7518ef9b` (`@sp4-codex` `#803`); fixed and verified on `CODE_SHA=7bc62a0ce40aa64161f9fdd5b3cf6447aeeadeca`.

#### Finding 1 (`#803`): Strict `cmd.exe` double-quote-only launcher grammar (`scripts/rehearse_m2.py`)
1. **Invariant.** Both wrapper unwrapping and the final launcher matcher must enforce the executing shell's quoting rules rather than accepting single-quoted executables on shells that treat single quotes as literal characters.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_build_graphify_cli_re`, `_GRAPHIFY_CLI_SEGMENT_RE`, `_GRAPHIFY_CLI_CMD_RE`, `_unwrap_shell_command`): **fixed here** — parameterized shared `_build_graphify_cli_re(allow_single_quote_launcher=..., allow_env_prefix=...)`; `cmd` `/c` validation runs `_GRAPHIFY_CLI_CMD_RE` (`allow_single_quote_launcher=False, allow_env_prefix=False`), rejecting `'graphify'`, `'graphify.exe'`, `'python' -m graphify`, `'python.exe' -m graphify`, and `FOO=1` prefixes both directly and after `/s /c "..."` unwrapping, while permitting `cmd.exe /c "graphify query 'check_x'"` (literal single-quoted query arg).
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: checked remaining `_unwrap_shell_command` branches (`_POSIX_SHELLS`, `_PWSH_SHELLS`); both shells treat `'...'` as real quoting (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless command predicate.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store/revision state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — both Claude `Bash` and Codex `command_executions` route through `_command_invokes_graphify` -> `_unwrap_shell_command` -> `_GRAPHIFY_CLI_CMD_RE`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous matcher.
   - Lens 6 (Authority, identity and scope): `fixed here` — single-quoted launcher names (`'graphify'`, `'graphify.exe'`, `'python'`) and `FOO=1` prefixes cannot masquerade as valid `cmd.exe` invocations.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — any invalid `cmd` launcher fails `_GRAPHIFY_CLI_CMD_RE` -> returns `None` -> `False`.
   - Lens 8 (What actually left, and to whom): `not applicable` — local transcript validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — aligns with Windows `cmd.exe` quoting (only `"` quotes executables; `'` is literal).
   - Lens 10 (Evidence and oracles): `fixed here` — positive controls (`cmd.exe /d /s /c "graphify query 'check_x'"`, `"python -m graphify query check_x"`, `"C:\...\graphify.exe" query check_x`) pass while `'graphify'`, `'graphify.exe'`, `'python'`, `"'graphify' ..."`, `"'python.exe' ..."`, and `FOO=1` fail across both transcript paths; killed `mutant2l_cmd_single_quote_launcher` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes reflect shell-accurate `cmd.exe` launcher quoting.

#### Finding 2 (`#803`): Reject all non-ASCII whitespace and enforce exact ASCII spaces (`scripts/rehearse_m2.py`)
1. **Invariant.** Command tokenization and matching must recognize only exact ASCII space (`' '`) as an unquoted word separator and fail closed on any control character or non-ASCII whitespace character.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_has_control_or_newline`, `_split_leading_token`, `_unwrap_shell_command`, `_command_invokes_graphify`, `_build_graphify_cli_re`): **fixed here** — `_has_control_or_newline` rejects `ord(ch) < 32 or ord(ch) == 127 or (ch.isspace() and ch != " ")` (`\u00a0`, `\u0085`, `\u2028`, `\t`, `\r`, `\n`, `\x00`) upfront in both `_command_invokes_graphify` and `_unwrap_shell_command`; `_split_leading_token` and `.strip(" ")` use literal `" "` instead of `.strip()`/`.isspace()`/`.split(None)`; `_build_graphify_cli_re` uses literal `" "` and `re.ASCII`.
   - `scripts/_m2_helpers.py`: checked for command tokenizers; none exist (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless string predicate.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no state persisted.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — Python `.strip()`, `.lstrip()`, `.split(None)`, `.isspace()`, and regex `\s` eliminated in favor of explicit `' '` + `re.ASCII` + upfront rejection across both Claude and Codex paths.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous helper.
   - Lens 6 (Authority, identity and scope): `holds` — non-ASCII whitespace cannot create mismatched token boundaries between validator and shell.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — `\u00a0`, `\u0085`, `\u2028`, `\t`, `\x00` fail closed everywhere in raw command or quoted args.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — POSIX/Windows shells treat `\u00a0`/`\u0085`/`\u2028` as literal bytes/characters rather than argument delimiters.
   - Lens 10 (Evidence and oracles): `fixed here` — rejects `bash -c\u00a0'...'`, `bash -c\u0085'...'`, `bash -c\u2028'...'`, `graphify\u00a0query x`, `graphify query\u2028x`, `graphify query "x\ty"`, `graphify query "x\u00a0y"`; killed `mutant2k_unwrap_allow_tab_or_unicode_space` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes consistently enforce ASCII space (`' '`) token separation.

#### Verification Receipts on Final Code Commit (`CODE_SHA=7bc62a0ce40aa64161f9fdd5b3cf6447aeeadeca`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `7bc62a0ce40aa64161f9fdd5b3cf6447aeeadeca`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:f93fe0caf78323d10fe9c33a39930999065513496c5c43f746629cb4d51de77f`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 176.40s (0:02:56)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 140.77s (0:02:20)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 136.95s (0:02:16)`** (`rc=0`)
- **Isolated `#769`–`#803` Live Call-Site Probe & Single-Fault Mutants (`19/19` killed `rc=1`, `7m15s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27409-6968-75dd-87ed-88abe0d51557/delivery_id=01a27409-6970-7870-bae3-d8f914a5c8c2`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#803`): passes `cmd.exe /d /s /c "graphify query 'check_x'"`, `"python -m graphify query check_x"`, `"C:\...\graphify.exe" query check_x`; rejects `cmd.exe /c 'graphify' query x`, `'graphify.exe'`, `'python' -m graphify`, `cmd.exe /d /s /c "'graphify' query x"`, `cmd.exe /c FOO=1 graphify query x`, `bash -c\u00a0'...'`, `\u0085`, `\u2028`, `graphify\u00a0query x`, `graphify query "x\ty"`, `graphify query "x\u00a0y"`.
  - All `19/19` mutants killed (`rc=1`), including `#803` mutants `mutant2k_unwrap_allow_tab_or_unicode_space` and `mutant2l_cmd_single_quote_launcher`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `4m29s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `7bc62a0ce40aa64161f9fdd5b3cf6447aeeadeca`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=7bc62a0ce40aa64161f9fdd5b3cf6447aeeadeca`, `git_tree=49c92abfed0773559705354a5d91e493e82441ca`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#807` Remediation Addendum (2026-12-14)

Remediates the two Important shell-quoting findings observed on `625b4488` (`@sp4-codex` `#807`); fixed and verified on `CODE_SHA=40fa7a029357b5c3d57753b6166af0b39d0caef3`.

#### Finding 1 (`#807`): Exact `cmd.exe` `/c` and `/s` command-line quote stripping (`scripts/rehearse_m2.py`)
1. **Invariant.** Command-line parsing for `cmd.exe` must track `/s` and apply Windows `cmd /?` quote-preservation vs first/last-quote-stripping rules before matching the launcher.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_unwrap_cmd_c_quotes`, `_unwrap_shell_command` `cmd` branch): **fixed here** — tracked `saw_s` across `_CMD_NOARG_FLAGS` prior to `/c`; `_unwrap_cmd_c_quotes(after, saw_s=saw_s)` preserves quotes only when `not saw_s`, exactly two `"` exist with `quotes[0] == 0`, whitespace appears between them, non-empty args follow, and no `&<>()@^|` characters appear between them; otherwise (including all `/s /c` invocations) strips the leading `"` and final `"` while preserving trailing text, then validates via `_GRAPHIFY_CLI_CMD_RE`.
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: verified no other `cmd.exe` `/c` unwrapper exists (`_POSIX_SHELLS` and `_PWSH_SHELLS` checked separately) (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless command-line parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no persisted state modified.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — both Claude `Bash` and Codex `command_executions` invoke `_command_invokes_graphify` -> `_unwrap_shell_command` -> `_unwrap_cmd_c_quotes`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous predicate.
   - Lens 6 (Authority, identity and scope): `holds` — broken `/s /c "C:\Program Files\..." query x` commands cannot spoof quoted binary execution.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — unclosed leading `"` (`last_q == 0`) or unquoted-space paths post-`/s` strip return `None` -> `False`.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — reproduces Windows `cmd /?` rule 1 (no `/s` + exact 2-quote spaced path with args) vs rule 2 (strip first & last `"`).
   - Lens 10 (Evidence and oracles): `fixed here` — accepts `cmd.exe /c "C:\Program Files\Tools\graphify.exe" query x`, `/c "C:\Program Files\Tools\python.exe" -m graphify query x`, `/d /s /c ""C:\Program Files\Tools\graphify.exe" query x"`, and `/d /s /c ""C:\Program Files\Tools\python.exe" -m graphify query x"`; rejects `/d /s /c "C:\Program Files\Tools\graphify.exe" query x` and `python.exe` variant across both transcript paths; killed `mutant2j_cmd_s_quote_preserving_bug` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes accurately describe `cmd /c` + `/s` quote semantics.

#### Finding 2 (`#807`): PowerShell quoted launchers require `& ` call operator (`scripts/rehearse_m2.py`)
1. **Invariant.** On PowerShell wrappers, a quoted executable launcher earns credit only when invoked via the `& ` call operator; without `& `, only unquoted launchers are valid.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_build_graphify_cli_re`, `_GRAPHIFY_CLI_PWSH_UNQUOTED_RE`, `_GRAPHIFY_CLI_PWSH_AMP_RE`, `_unwrap_shell_command` `_PWSH_SHELLS` branch): **fixed here** — parameterized `_build_graphify_cli_re(launcher_quotes=..., allow_env_prefix=...)`; PowerShell tracks `had_amp = bool(re.match(r"^ *& +", inner))` before stripping `& ` and enforces `_GRAPHIFY_CLI_PWSH_AMP_RE` (`launcher_quotes=('"', "'")`, `allow_env_prefix=False`) when `had_amp` is True vs `_GRAPHIFY_CLI_PWSH_UNQUOTED_RE` (`launcher_quotes=()`, `allow_env_prefix=False`) when False.
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: checked POSIX (`_POSIX_SHELLS`, quoted launchers valid directly without `& `) and `cmd` (`_CMD_SHELLS`, double-quote-only via `_GRAPHIFY_CLI_CMD_RE`) (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — pure string parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript validation only.
   - Lens 4 (Every path to the same invariant): `fixed here` — applies uniformly to `pwsh` and `powershell` / `powershell.exe` across both Claude and Codex transcript paths.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous check.
   - Lens 6 (Authority, identity and scope): `holds` — quoted PowerShell string literals without `& ` cannot masquerade as executed commands.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — quoted launchers without `& ` fail `_GRAPHIFY_CLI_PWSH_UNQUOTED_RE` -> `None` -> `False`.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — matches PowerShell's parser where `'exe' arg` or `"exe" arg` is a syntax error without `& `.
   - Lens 10 (Evidence and oracles): `fixed here` — accepts `pwsh -Command "graphify query 'check_x'"`, `pwsh ... -Command "& 'graphify.exe' query 'check_x'"`, `powershell.exe -Command "& 'C:\Program Files\Tools\python.exe' -m graphify query check_x"`; rejects `pwsh -Command "'graphify' query x"`, `pwsh -Command "\"graphify\" query x"`, and `powershell.exe -Command "'python' -m graphify query x"` across both transcript paths; killed `mutant2m_pwsh_quoted_without_amp` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — notes and docstrings explicitly separate `& `-invoked vs unquoted PowerShell launchers.

#### Verification Receipts on Final Code Commit (`CODE_SHA=40fa7a029357b5c3d57753b6166af0b39d0caef3`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `40fa7a029357b5c3d57753b6166af0b39d0caef3`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:88e47c576722e44b3fdcf552639a19f0d0315287073f637e076d0dd5df27e0c1`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 143.04s (0:02:23)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 144.56s (0:02:24)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 140.06s (0:02:20)`** (`rc=0`)
- **Isolated `#769`–`#807` Live Call-Site Probe & Single-Fault Mutants (`20/20` killed `rc=1`, `8m37s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27426-267b-7924-b2af-70d18ecbf483/delivery_id=01a27426-2684-7d64-84d2-b5130f115015`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#807`): passes `cmd /c "C:\Program Files\Tools\graphify.exe" query x`, `/d /s /c ""C:\Program Files\Tools\graphify.exe" query x"`, `pwsh -Command "graphify query 'check_x'"`, `powershell.exe -Command "& 'C:\Program Files\Tools\python.exe' -m graphify query check_x"`; rejects `/d /s /c "C:\Program Files\Tools\graphify.exe" query x` (`graphify.exe` & `python.exe`), `pwsh -Command "'graphify' query x"`, `"\"graphify\" query x"`, `powershell.exe -Command "'python' -m graphify query x"`.
  - All `20/20` mutants killed (`rc=1`), including `#807` mutants `mutant2j_cmd_s_quote_preserving_bug` and `mutant2m_pwsh_quoted_without_amp`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `4m59s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `40fa7a029357b5c3d57753b6166af0b39d0caef3`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=40fa7a029357b5c3d57753b6166af0b39d0caef3`, `git_tree=3a56989ee5d60a684e6653ddf1508ee70ac45a89`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#813` Remediation Addendum (2026-12-14)

Remediates the two Important findings observed on `c973abbc` (`@sp4-codex` `#813`); fixed and verified on `CODE_SHA=acedb53e02b7bb79c0ed8bdb972c0349dcb006da`.

#### Finding 1 (`#813`): Verify spaced quoted `cmd.exe` executables exist (`scripts/rehearse_m2.py`)
1. **Invariant.** Command-line parsing for `cmd.exe` may preserve or credit a quoted executable path containing spaces only when that quoted string names an existing executable file on disk.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_is_existing_file`, `_unwrap_cmd_c_quotes`, `_unwrap_shell_command` `cmd` branch): **fixed here** — `_unwrap_cmd_c_quotes` requires `_is_existing_file(between)` before preserving quotes under `cmd /?` Rule 1 when `" " in between`, and after `/s /c` stripping the `cmd` branch also verifies `_is_existing_file(quoted_launcher)` whenever a double-quoted launcher contains `" "`.
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: checked POSIX and PowerShell launcher rules (`cmd` is the only wrapper with `cmd /?` Rule 1 quote preservation) (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless command validation.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no persisted state modified.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — enforces `_is_existing_file` across both `/d /c` Rule 1 and `/d /s /c "..."` outer-unwrapped `cmd` launchers for Claude and Codex transcripts.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous check.
   - Lens 6 (Authority, identity and scope): `holds` — non-executable phrases like `"echo C:\Tools\graphify.exe"` cannot impersonate spaced executable binaries.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — `_is_existing_file` catches `OSError` and returns `False`, failing closed on invalid/nonexistent spaced executable strings.
   - Lens 8 (What actually left, and to whom): `not applicable` — local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — matches Windows `cmd.exe /c` checking whether the spaced quoted string resolves to an actual file on disk before preserving quotes.
   - Lens 10 (Evidence and oracles): `fixed here` — real temp spaced files (`Spaced Tools\graphify.exe` & `python.exe`) pass both `/c` and `/s /c ""...""`; `"echo C:\Tools\graphify.exe"` and `"echo C:\Tools\python.exe"` fail across both `/d /c` and `/d /s /c` and both transcript paths; killed `mutant2n_cmd_echo_spaced_exe` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes consistently document file-backed spaced-executable validation for `cmd.exe`.

#### Finding 2 (`#813`): Reject Unicode smart quotes and restrict unquoted launcher charsets (`scripts/rehearse_m2.py`)
1. **Invariant.** Launcher path matching and shell syntax validation must reject Unicode smart-quote delimiters and allow only ASCII-safe unquoted path characters so curly quotes cannot masquerade as unquoted paths.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_SMART_QUOTES`, `_SHELL_METACHARACTERS`, `_build_graphify_cli_re`): **fixed here** — added `_SMART_QUOTES = frozenset("\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u2032\u2033\u2039\u203a\u00ab\u00bb")` into `_SHELL_METACHARACTERS` so `_has_disallowed_shell_syntax` rejects smart quotes everywhere, and tightened unquoted path character classes in `_build_graphify_cli_re` from `[^ ;&|'"]+` to `[A-Za-z0-9_.:@/\\~+-]+`.
   - `scripts/_m2_helpers.py`: checked for shell-command regexes; none exist (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — pure regex/character check.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — covers all launcher variants (`graphify`, `graphify.exe`, `python -m graphify`, env prefixes) across `pwsh`, `powershell.exe`, `cmd`, `bash`, and direct runs in Claude and Codex transcripts.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous check.
   - Lens 6 (Authority, identity and scope): `holds` — smart-quoted strings cannot bypass `& `-required launcher validation on PowerShell.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — fails closed on all curly/smart single/double quotes, primes, and guillemets plus non-ASCII unquoted launcher chars.
   - Lens 8 (What actually left, and to whom): `not applicable` — local transcript check only.
   - Lens 9 (The world outside the daemon): `fixed here` — reflects PowerShell treating Unicode smart quotes (`‘`, `’`, `“`, `”`) as string delimiters.
   - Lens 10 (Evidence and oracles): `fixed here` — rejects `pwsh -Command "‘C:\Tools\graphify.exe query x"` (Claude & Codex), `pwsh -Command "“C:\Tools\graphify.exe” query x"`, `powershell.exe -Command "‘python’ -m graphify query x"`, and `graphify query ‘hello’`; killed `mutant2o_pwsh_smart_quote_launcher` (`rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes consistently specify ASCII-safe unquoted launcher charsets and smart-quote rejection.

#### Verification Receipts on Final Code Commit (`CODE_SHA=acedb53e02b7bb79c0ed8bdb972c0349dcb006da`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `acedb53e02b7bb79c0ed8bdb972c0349dcb006da`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:edf88cfa47caa969b1dac2d22728375e6e24f9af66cbc4ee79aed4d36566e3ee`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 143.13s (0:02:23)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 152.10s (0:02:32)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 157.96s (0:02:37)`** (`rc=0`)
- **Isolated `#769`–`#813` Live Call-Site Probe & Single-Fault Mutants (`22/22` killed `rc=1`, `8m01s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27444-c777-74ba-8ffc-d176eb21385d/delivery_id=01a27444-c782-705d-8884-e6bb8df7d73c`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#813`): real spaced temp executables pass `/c` & `/d /s /c ""...""`; rejects `"echo C:\Tools\graphify.exe"` & `"echo C:\Tools\python.exe"` on `/d /c` & `/d /s /c`, plus `pwsh`/`powershell.exe` smart-quote bypasses (`‘`, `“`, `”`) across Claude & Codex paths.
  - All `22/22` mutants killed (`rc=1`), including `#813` mutants `mutant2n_cmd_echo_spaced_exe` and `mutant2o_pwsh_smart_quote_launcher`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `3m53s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `acedb53e02b7bb79c0ed8bdb972c0349dcb006da`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=acedb53e02b7bb79c0ed8bdb972c0349dcb006da`, `git_tree=4c2aa00af8062070795cb914e38652757396ba60`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#819` Remediation Addendum (2026-12-14)

Remediates both Important findings observed on `dcd28ac8` (`@sp4-codex` `#819`); fixed and verified on `CODE_SHA=e1e0fc9d4b380cc59f89bf3e8af16499b9551c6b`.

#### Finding 1 & Finding 2 (`#819`): Purely static command/launcher validation with zero filesystem I/O and UNC/device rejection (`scripts/rehearse_m2.py`)
1. **Invariant.** Transcript command validation must remain purely static with zero filesystem or network probes, and must reject spaced quoted `cmd.exe` launchers and UNC/device launcher prefixes (`\\`, `//`, `/\`, `\/`) fail-closed.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_unwrap_cmd_c_quotes`, `_unwrap_shell_command`, `_build_graphify_cli_re`, `_GRAPHIFY_CLI_CMD_RE`): **fixed here** — deleted `_is_existing_file` (`Path.is_file()`) completely; `_unwrap_cmd_c_quotes` now returns `None` statically whenever `not saw_s` and `" " in between and after`; `_build_graphify_cli_re` sets `allow_spaced_quoted_launcher=False` on `_GRAPHIFY_CLI_CMD_RE` (only `[A-Za-z0-9_.:@/\\~+-]+` in `cmd` quoted launchers, zero spaces) and rejects `(?!['\"]?[/\\]{2})` across all launchers, while `_unwrap_shell_command` rejects `raw_exe.startswith(("\\\\", "//", "/\\", "\\/"))`.
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: verified no other transcript command parser performs filesystem I/O (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless string parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no state persisted.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — zero filesystem I/O and UNC/device rejection apply identically across Claude `Bash` `tool_uses`, Codex `command_executions`, wrapper executables, and inner launchers.
   - Lens 5 (Concurrency, shutdown and cutoffs): `holds` — simplified away `_is_existing_file` completely.
   - Lens 6 (Authority, identity and scope): `fixed here` — verifier CWD and filesystem state cannot influence launcher validation (`Path.is_file()` eliminated).
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — spaced Rule-1 `cmd` launchers (`"echo C:\Tools\graphify.exe"`, `"C:\Program Files\..."`) and all UNC/device paths (`\\server\share\...`, `//server/share/...`, `\\?\C:\...`) fail closed (`False`).
   - Lens 8 (What actually left, and to whom): `fixed here` — transcript strings can no longer trigger outbound SMB/network filesystem probes.
   - Lens 9 (The world outside the daemon): `fixed here` — zero reliance on host disk state or network mounts during transcript inspection.
   - Lens 10 (Evidence and oracles): `fixed here` — positive controls (`cmd /c "graphify query x"`, `cmd /c graphify query x`, `cmd /c "C:\venv\Scripts\graphify.exe" query check_x`, `cmd /d /s /c "C:\Tools\graphify.exe query x"`, `pwsh -Command "& 'C:\Program Files\Tools\python.exe' -m graphify query check_x"`) pass; spaced CMD launchers (`"echo ..."`, `"C:\Program Files\..."`) and UNC/device prefixes (`\\server\share\...`, `//server/share/...`, `\\?\...`, `\\server\share\cmd.exe`) fail; killed `23/23` isolated mutants (`mutant2n_cmd_echo_spaced_exe` & `mutant2p_unc_launcher_bypass`, `rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes document purely static validation with zero filesystem probes.

#### Verification Receipts on Final Code Commit (`CODE_SHA=e1e0fc9d4b380cc59f89bf3e8af16499b9551c6b`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `e1e0fc9d4b380cc59f89bf3e8af16499b9551c6b`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:ae8442047c1f3037eddefe4dae27e194e0a18778d72f152e4422e7fb5156cebf`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 138.66s (0:02:18)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 159.66s (0:02:39)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 221.78s (0:03:41)`** (`rc=0`)
- **Isolated `#769`–`#819` Live Call-Site Probe & Single-Fault Mutants (`23/23` killed `rc=1`, `8m59s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27470-92bd-7d85-9981-ade11affb17a/delivery_id=01a27470-92c5-7693-9ae8-8f5c82edce32`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#819`): positive controls (`cmd /c "graphify query x"`, `cmd /c graphify query x`, `cmd /c "C:\venv\Scripts\graphify.exe" query check_x`, `cmd /d /s /c "C:\Tools\graphify.exe query x"`, `pwsh -Command "& 'C:\Program Files\Tools\python.exe' -m graphify query check_x"`) pass; spaced CMD launchers and UNC/device paths (`\\server\share\...`, `//server/share/...`, `\\?\...`, `\\server\share\cmd.exe`) fail.
  - All `23/23` mutants killed (`rc=1`), including `#819` mutants `mutant2n_cmd_echo_spaced_exe` and `mutant2p_unc_launcher_bypass`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `4m15s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `e1e0fc9d4b380cc59f89bf3e8af16499b9551c6b`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=e1e0fc9d4b380cc59f89bf3e8af16499b9551c6b`, `git_tree=22e83daf24c09f609a10f635dd2a361951de9f59`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#827` Remediation Addendum (2026-12-14)

Remediates the sole Important finding observed on `6c53cb8d` (`@sp4-codex` `#827`); fixed and verified on `CODE_SHA=d650a6e57718c9770723abbdbd32a2dfebc72ead`.

#### Finding 1 (`#827`): Reject spaced quoted `cmd /c` commands without explicit `/s` (`scripts/rehearse_m2.py`)
1. **Invariant.** Transcript validation must reject any `cmd /c "..."` command whose quote preservation or launcher identity depends on host filesystem state, regardless of whether arguments follow the closing quote.
2. **Sibling sweep.**
   - `scripts/rehearse_m2.py` (`_unwrap_cmd_c_quotes`): **fixed here** — dropped `and after`, failing closed (`return None`) whenever `not saw_s`, `len(quotes) == 2`, `quotes[0] == 0`, and `" " in between`. Spaced quoted `cmd` bodies require explicit `/s /c "..."` (or unquoted `cmd /c graphify query x`).
   - `scripts/_m2_helpers.py` & `scripts/rehearse_m2.py`: checked POSIX (`_POSIX_SHELLS`, single-quoted/double-quoted script is always parsed by shell, never disk lookup), PowerShell (`_PWSH_SHELLS`), and `/s /c` (`_GRAPHIFY_CLI_CMD_RE` enforces `allow_spaced_quoted_launcher=False`) (**holds**).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — stateless command parser.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — no store state touched.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — transcript check only.
   - Lens 4 (Every path to the same invariant): `fixed here` — applies across both Claude `Bash` and Codex `command_executions` for any fully quoted or argument-followed `cmd /c` body without `/s`.
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — synchronous check.
   - Lens 6 (Authority, identity and scope): `holds` — fully quoted `cmd /c "C:\Tools\graphify.exe query sample.exe"` cannot impersonate `graphify` when CMD would execute `"...\sample.exe"`.
   - Lens 7 (Fail closed at limits and on the unknown): `fixed here` — any spaced Rule-1 `cmd /c "..."` body without `/s` returns `None` -> `False`.
   - Lens 8 (What actually left, and to whom): `not applicable` — zero disk/network probes; local validation only.
   - Lens 9 (The world outside the daemon): `fixed here` — eliminates reliance on whether a quoted spaced command string exists on disk under `cmd /?` Rule 1.
   - Lens 10 (Evidence and oracles): `fixed here` — positive controls (`cmd.exe /c graphify query x`, `cmd.exe /d /s /c "graphify query 'check_x'"`, `cmd.exe /d /s /c "C:\Tools\graphify.exe query x"`, `cmd.exe /d /s /c "python -m graphify query check_x"`, `cmd.exe /c "C:\venv\Scripts\graphify.exe" query check_x`) pass; `cmd.exe /c "C:\Tools\graphify.exe query sample.exe"` (Claude & Codex), `cmd.exe /c "graphify query x"`, and `cmd.exe /c "python -m graphify query x"` fail; killed `24/24` isolated mutants (`mutant2q_cmd_c_without_s_spaced_body`, `rc=1`).
   - Lens 11 (The document agrees with itself): `holds` — docstrings and notes reflect explicit `/s /c` or unquoted `/c` requirements.

#### Verification Receipts on Final Code Commit (`CODE_SHA=d650a6e57718c9770723abbdbd32a2dfebc72ead`)
- **Test Seal (`v10` scratch manifest, `314` files, `sha256:5d6b2f9c8597f0e0d0f13004eacf3b9850288b46644438f0ed68d3bf3b97814e`):** `{"ok": true}` before and after all verification runs.
- **Exact `.verification/task9-seal.json` Changed File Hashes on `d650a6e57718c9770723abbdbd32a2dfebc72ead`:**
  - `scripts/_m2_helpers.py`: `sha256:9f882b99e26f9e794bc80bab121ad9e25ebc03e9f67f8233bb1721f054de8b9b`
  - `scripts/rehearse_m2.py`: `sha256:95408bffcc8864fd8730be6b3894a2c5d5d0ba2af02aa02946f3577dc21db6c7`
  - `tests/integration/test_sp4_remed_d_m2.py`: `sha256:502bddb94f0c050d9d265ba1ac0db639f6e94bddc272fa5939a92cddf249822a`
- **Static Checks:**
  - `uv run --offline ruff check scripts/_m2_helpers.py scripts/rehearse_m2.py` -> `All checks passed!` (`rc=0`)
  - `uv run --offline mypy --strict scripts/_m2_helpers.py scripts/rehearse_m2.py` (`MYPYPATH=src`) -> `Success: no issues found in 2 source files` (`rc=0`)
  - `uv run --offline lint-imports` -> `Analyzed 363 files, 2628 dependencies.` / `Contracts: 2 kept, 0 broken.` (`rc=0`)
- **Dual-Python + `-O` Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`23 passed in 140.26s (0:02:20)`** (`rc=0`)
  - Python `3.14.3 -O`: **`23 passed, 1 warning in 138.61s (0:02:18)`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`23 passed in 137.12s (0:02:17)`** (`rc=0`)
- **Isolated `#769`–`#827` Live Call-Site Probe & Single-Fault Mutants (`24/24` killed `rc=1`, `9m33s`):**
  - Unmodified Criterion 4 call-site: `LIVE_C4_FAIL_MSG=Criterion 4 vu_run did not itself return ok prepare_task for task_id=01a27486-10c7-7c16-b230-407d6170737f/delivery_id=01a27486-10cf-777b-ab8a-b284330fed67`; `mutant1b_live_callsite_skip_verify_criterion4` killed (`AssertionError: Bypassed live Criterion 4 call site to Criterion 5 (REACHED_C5_AFTER_C4)`).
  - Test `2f` (`#827`): rejects `cmd.exe /c "C:\Tools\graphify.exe query sample.exe"` (Claude & Codex), `cmd.exe /c "graphify query x"`, and `cmd.exe /c "python -m graphify query x"` while preserving unquoted `cmd.exe /c graphify query x` and `/d /s /c "..."` controls.
  - All `24/24` mutants killed (`rc=1`), including `#827` mutant `mutant2q_cmd_c_without_s_spaced_body`.
- **Live Windows Real-Checkout Native M2 E2E (`python -O scripts/rehearse_m2.py --mode native --owner-approved`, `4m31s`, `rc=0`):**
  - Verified on committed `CODE_SHA` `d650a6e57718c9770723abbdbd32a2dfebc72ead`: O9 `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`build_digest=sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`), `passed=true`, `receipt_kind="native"`, `criterion4_variant_verified=true`, `bootstrap_cleanup_verified=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `real_task_provenance.repo_origin_kind="real_git_checkout"`, `synthetic_repos_seeded=false`, `repo_x` (`super-brain2`, `tracked_src_py_count=363`, `git_head=d650a6e57718c9770723abbdbd32a2dfebc72ead`, `git_tree=42d9df514f38c80b86c2872f3af091ba55485734`), `repo_y` (`shared-agent-brain`, `tracked_src_py_count=73`, `git_head=6d2d364c5b9614eac18dec87e565434937913d3e`, `git_tree=ab33144953eb3fe2e9e2f7f3ceafed797556909d`), `--mode fixture` under `-O` (`fixture_passed=true`), and both cloned checkouts strictly clean post-run (`0` leaks).

---

### Stage-2 Codex `#831` / `#833` / `#835` Docs-Only Attribution Addendum (2026-12-14)

Remediates the docs-only Important findings observed on `e1f6331b` (`@sp4-codex` `#831`), `787e0126` (`@sp4-codex` `#833`), and `ad82f9c7` (`@sp4-codex` `#835`); `CODE_SHA=d650a6e57718c9770723abbdbd32a2dfebc72ead` is unchanged (`git diff d650a6e5..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` is empty).

1. **Invariant.** Each remediation record must cite evidence spanning every finding-observed and fix revision claimed in the audit and distinguish observed revisions from verified fix revisions.
2. **Sibling sweep.** Audited ALL Stage-2 and F16-reopen addendum headers (`#760`–`#835`) in `docs/notes/2026-12-11-sp4-remed-stream-d.md` via `rg -n`, `git log --oneline -n 65`, and swarm board posts (`#760`–`#835`, including `#800` explicitly citing `HEAD=a1519bc5` for `#797`/`#800`):
   - Updated `#789`–`#827` (`#789`: `39bc2234` -> `064b6b55`, `#793`: `9f7c83ea` -> `aced3fd8`, `#797`/`#800`: both on `a1519bc5` -> `59a7980e`, `#803`: `7518ef9b` -> `7bc62a0c`, `#807`: `625b4488` -> `40fa7a02`, `#813`: `c973abbc` -> `acedb53e`, `#819`: `dcd28ac8` -> `e1e0fc9d`, `#827`: `6c53cb8d` -> `d650a6e5`).
   - Updated `#760`–`#786` per `#833` (`#760`: `7295c084` -> `034d7b7f`, `#763`: `2b97638a` -> `6b3eec1f`, `#765`: `9a49af98` -> `4b087504`, `#767`: `d178d13c` -> `20182460`, `#769`: `382bf202` -> `de2c673f`, `#771`: `fa6dd24c` -> `757ef11e`, `#773`: `0af1c1d9` -> `006e4f97`, `#778`: `2bcaf4ee` -> `3f8d68ab`, `#786`: `bb2a557a` -> `19189ea4`).
   - Recorded `#831` (`e1f6331b`), `#833` (`787e0126`), and `#835` (`ad82f9c7`) docs-only attributions (`CODE_SHA=d650a6e57718c9770723abbdbd32a2dfebc72ead` unchanged).
3. **Lens table.**
   - Lens 1 (Crash between two durable steps): `not applicable` — markdown documentation edit only.
   - Lens 2 (Restore, rollback and migration rewind state): `not applicable` — docs-only audit trail.
   - Lens 3 (Old binaries, old data, version fences): `not applicable` — docs-only edit.
   - Lens 4 (Every path to the same invariant): `fixed here` — fixed `#827`, `#789`–`#819`, `#760`–`#786`, and Lens 10 evidence scope consistently (`#831`, `#833`, `#835`).
   - Lens 5 (Concurrency, shutdown and cutoffs): `not applicable` — documentation only.
   - Lens 6 (Authority, identity and scope): `holds` — code commit `d650a6e57718c9770723abbdbd32a2dfebc72ead` and protected trees remain untouched (`git diff d650a6e5..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/` empty).
   - Lens 7 (Fail closed at limits and on the unknown): `not applicable` — documentation only.
   - Lens 8 (What actually left, and to whom): `holds` — full-file leak scan confirms `0` user/local paths.
   - Lens 9 (The world outside the daemon): `not applicable` — documentation only.
   - Lens 10 (Evidence and oracles): `fixed here` — verified every observed SHA vs fixed `CODE_SHA` across `#760`–`#835` using `git log --oneline -n 65` AND swarm board posts (`#760`–`#835`, including `#800` explicitly recording `HEAD=a1519bc5` for `#797`/`#800`), plus `v10` LF seal (`{"ok": true}`) and empty `git diff d650a6e5..HEAD -- src/ scripts/ tests/ pyproject.toml .verification/`.
   - Lens 11 (The document agrees with itself): `fixed here` — sibling sweep and Lens 10 both cite `git log --oneline -n 65` + board posts `#760`–`#835`, and all addendum headers agree on observed SHA vs fixed `CODE_SHA`.









