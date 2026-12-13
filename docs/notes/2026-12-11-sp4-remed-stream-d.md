# SP4 Remediation · Stream D (`F16`–`F18`) Fix Notes & Evidence

- **Scope:** Fixture Phase (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, `docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`). Live `--mode native` execution is reserved for Step 5 after Streams A/B/C/E converge.
- **Oracle Seal:** Merged v5 reseal (`1c97f1db4605e9cd3574ae6affbefcc5daffb87f`, manifest `C:/Users/letru/.gemini/antigravity/brain/c3b9a06f-88c1-428c-8aa7-b2fc16923deb/scratch/sp4-remediation-test-seal.json`, digest `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`, `310` files); `test_lock.py check` verified `ok: true` before and after verification.
- **MCP Delivery Gap (`bug-proof-testing`):** No `ensemble_super_brain` MCP tool was attached in this worker harness; applied the full local skill (`C:/Users/letru/.agents/skills/bug-proof-testing/SKILL.md`) and repo remediation ledger (`docs/notes/2026-12-10-sp4-remediation-ledger.md`).

---

## Finding `F16` · Strict Native vs Fixture Separation & Registered Observer Gate

### 1. Invariant
A native verification context or gate receipt must verify all host, observer-channel, build-digest, TTL, default-daemon-wiring, and layer-2 invariants fail-closed against live runtime evidence, and must never admit or emit fixture-synthesized or hybrid provenance labels.

### 2. Sibling Sweep
- `scripts/_m2_helpers.py:build_native_o9_review_context`: previously checked only `receipt_kind == NATIVE`, `host_version`, and `profile_config_digest`, omitting `verify_review_host_receipt(...)` (observer channel trust, TTL against `clock.now()`, receipt digest integrity, probe completeness, Win32 deadline detail) and synthetic receipt ID checks. Fixed here.
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`--mode fixture`): previously emitted `"receipt_kind_for_gate": "synthetic_native_for_fixture_control"` in `o9_review_profile`. Fixed to `"fixture"`.
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`--mode native`): previously bypassed default daemon config via `DaemonTestHooks(host_version_resolver=..., review_profile_resolver=..., review_runner=..., accepted_build_digests=...)` and hardcoded `"codex": "0.174.0"`. Fixed to stage `review_host_receipt.json` & `review_accepted_build_digests.json` in `data_root`, pass `hooks=None` (real default daemon config), probe live `codex` version, and gate `passed` on `native_gate_ok`.
- `src/superbrain/domain/improvement/review_input.py:verify_review_profile_receipt` and `src/superbrain/adapters/harness/_receipt_verify.py:verify_review_host_receipt`: checked; already reject `FIXTURE` receipts (`allow_fixture=False`), unregistered observer channels, untrusted build digests, and expired TTLs.
- `scripts/rehearse_m2.py:_run_fixture_pending_fallback_control`: checked; uses `ReviewReceiptKind.FIXTURE` and emits `receipt_kind="fixture"`.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | not applicable | `build_native_o9_review_context` and `run_m2_rehearsal` write isolated run-local configs and do not perform two-phase durable store mutations. |
| 2 | Restore, rollback and migration rewind state | not applicable | M2 harness driver checks O9 receipt/config/task state on fresh run roots; store restore is owned by kernel/Stream B/C. |
| 3 | Old binaries, old data, version fences | holds | Enforces `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, live `probe_installed_host_version`, and `DEFAULT_RECEIPT_MAX_AGE_S` TTL via `verify_review_host_receipt`. |
| 4 | Every path to the same invariant | fixed here | Both `build_native_o9_review_context` and `run_m2_rehearsal(mode="native")` enforce registered observer (`DEFAULT_OBSERVER_CHANNEL_ID`), `ReviewReceiptKind.NATIVE`, non-synthetic IDs, and `hooks=None`. |
| 5 | Concurrency, shutdown and cutoffs | holds | `live_m2_daemon(..., hooks=None)` uses bounded `ready_evt.wait(20s)` / `thr.join(10s)` and requires clean `[0]` daemon exit. |
| 6 | Authority, identity and scope | fixed here | Rejects unregistered observer channels (`"unregistered-observer-99"`, `"observer.test.win32"`), untrusted `build_digest`, and non-native/synthetic receipt IDs. |
| 7 | Fail closed at limits and on the unknown | fixed here | `verify_review_host_receipt` fails closed on missing/symlinked receipt files, future skew > 60s, age > `DEFAULT_RECEIPT_MAX_AGE_S`, or missing probes. |
| 8 | What actually left, and to whom | holds | All M2 receipt outputs pass through `sanitize_json`/`redact_text`; regenerated `fixture-m2-receipt.json` verified 0 secret/private-path leaks. |
| 9 | The world outside the daemon | holds | Pins resolved `claude.EXE`, `settings_file`, and `empty_mcp_file` SHA-256 digests in `AuthorizedProfileBinding` and probes live host binaries (`claude-code`, `codex`). |
| 10 | Evidence and oracles | fixed here | Positive native context twin + negative unregistered-observer & expired-TTL twins + fixture separation check all pass; `M1` observer-bypass mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | `o9_review_profile.receipt_kind_for_gate` is `"fixture"` in fixture receipts and `"native"` in native receipts, matching `receipt_kind` and `test_sp4_remed_d_m2.py` + `test_sp4_m2_rehearsal.py`. |

---

## Finding `F17` · Strict Criterion 5 Killed-Session Evaluator (§15 & §19)

### 1. Invariant
An M2 Criterion 5 killed-session acceptance check must accept only a durable draft/patch committed for the killed session's exact task or an MCP-delivered `skill_review_pending` fallback bound to that exact task and session, failing closed on `succeeded_no_candidate`, unlinked/discarded runs, and fixture capture in native mode.

### 2. Sibling Sweep
- `scripts/rehearse_m2.py:_execute_killed_session_review`: previously treated `succeeded_no_candidate` as acceptable, did not verify `skill_revisions`/`episodes` linkage for `succeeded_draft`/`succeeded_patch`, and checked only `"skill_review_pending" in degraded_codes` without verifying the `skill_review` MCP seam's `task_id`, `session_ref`, `source_window_digest`, and `reason` against `skill_review_pending` in SQLite. Fixed here.
- `scripts/rehearse_m2.py:evaluate_m2_criterion5_result`: added pure gate check applied to `kill_result` before `passed=True` (rejects `succeeded_no_candidate`, missing `skill_review_seam`, and `fixture_driver_seeded_session` when `is_native=True`).
- `scripts/rehearse_m2.py:_run_fixture_pending_fallback_control`: strengthened to also assert `pdata["skill_review"]["task_id"] == tid2` on the fallback `prepare_task` MCP response.
- `src/superbrain/application/_skill_review_finish.py` & `src/superbrain/storage/_skill_review_commit.py`: checked (untouched); `succeeded_no_candidate` remains a valid §19 runtime outcome while M2 Criterion 5 fails closed on it.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Verifies both `skill_review_windows` terminal state AND corresponding `skill_revisions` + `episodes` rows (or `skill_review_pending` + MCP `skill_review` seam). |
| 2 | Restore, rollback and migration rewind state | not applicable | Criterion 5 runs on a single rehearsal store without restore; epoch/revision linkage is checked via `(skill_id, revision_epoch, revision, digest)`. |
| 3 | Old binaries, old data, version fences | not applicable | Rehearsal driver exercises current store v14 / policy v11 and MCP v2 `SCHEMA_VERSION`. |
| 4 | Every path to the same invariant | fixed here | Both `_execute_killed_session_review` (primary Criterion 5), `evaluate_m2_criterion5_result` (final receipt gate), and `_run_fixture_pending_fallback_control` enforce exact task/session linkage. |
| 5 | Concurrency, shutdown and cutoffs | holds | Daemon review worker polling is deadline-bounded (`90s` native / `15s` fixture) and stops cleanly via `live_m2_daemon` context exit. |
| 6 | Authority, identity and scope | fixed here | Rejects `fixture_driver_seeded_session` or `RAW-M2-KILL-*` session IDs in `--mode native`, and verifies `repo_key == ws_x.repo_id` and `principal_id == 'system:worker:skill-review'`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Fails closed on `succeeded_no_candidate`, `served_only`, `discarded`, `parse_error`, `cancelled` without `skill_review_pending` row/seam, or unknown `capture_provenance`. |
| 8 | What actually left, and to whom | holds | Inspects `skill_review_pending` and MCP `prepare_task` `skill_review` seam without leaking raw tokens or private paths. |
| 9 | The world outside the daemon | holds | Native mid-task kill enforces `killed_while_alive=True`, `saw_prepare_before_kill=True`, and non-empty live `claude_session_id`. |
| 10 | Evidence and oracles | fixed here | Positive draft twin passes; `succeeded_no_candidate` and `{"bad": "shape"}` negative twins fail (`passed=False`); `M2` `succeeded_no_candidate` mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | Runtime §19 `succeeded_no_candidate` stays untouched in `src/`; M2 Criterion 5 gate matches §15/§19 and `test_sp4_remed_d_m2.py`. |

---

## Finding `F18` · Full-Tuple ReadAck Verifier & Claim vs Observed Separation on X & Y

### 1. Invariant
Every M2 delivery-and-acknowledgment gate must verify the complete correlated tuple `(Delivery, ServedReceipt, ReadAck, task_id, principal_id, full SkillRef, mandatory resource_digests, UsageRecord)` across every rehearsal workspace and keep agent claims strictly disjoint from independently observed check outcomes.

### 2. Sibling Sweep
- `scripts/rehearse_m2.py:_query_delivery_and_ack`: previously omitted `artifact_send_attempt.revision_epoch`, `artifact_read_ack.artifact_id`, `artifact_read_ack.revision_epoch`, and most `skill_usage` columns (`usage_id`, `delivery_id`, `principal_id`, `repo_id`, `task_id`, `skill_id`, `revision`, `served_receipt_id`, `read_mode`, `local_file_excluded`). Fixed here while preserving the `(store_db, *, delivery_id, skill_id)` signature and 2-call order (X then Y).
- `scripts/rehearse_m2.py:verify_m2_read_ack`: added full-tuple verifier checking every field across `delivery`, `served`, `read_ack`, `usage`, and expected `skill_revisions` `resource_digests` (`_query_expected_skill_resources`).
- `scripts/rehearse_m2.py:run_m2_rehearsal` (`step1b_summary` for X & `levels_y` for Y): enforced `verify_m2_read_ack` on BOTH Repo X (`bx_ev`) and Repo Y (`by_ev`) before `passed=True`, and separated `claimed_applied` (`applied_refs` / `agent_messages`, zero `check_*_passed` keys) from `observed_behavior` (`check_*_passed` / `stdout` / `state_sha256`, zero `applied_refs` keys) on both X and Y.
- `scripts/rehearse_m2.py` Criterion 2 (`2_disconnect_after_serve`) & Criterion 3 (`3_local_file_same_digest_control`): checked; Criterion 2 asserts `read_ack is None` (`valid_read_ack=False`) and Criterion 3 asserts `counts_after == counts_before`.

### 3. Eleven-Lens Check

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | Distinguishes `served_only` (Criterion 2, `read_ack is None`) from acknowledged delivery (`ack_id != served_receipt_id`, `usage` recorded with `local_file_excluded == 0`). |
| 2 | Restore, rollback and migration rewind state | fixed here | Verifies strict `type(x) is int` `revision_epoch` AND `revision` equality across `SkillRef`, `artifact_send_attempt`, `artifact_read_ack`, and `skill_usage`. |
| 3 | Old binaries, old data, version fences | not applicable | Operates on v14 store tables with extended `artifact_send_attempt` and `artifact_read_ack` columns. |
| 4 | Every path to the same invariant | fixed here | Both Repo X (`step1b`) and Repo Y (`step1e`) in both `--mode fixture` and `--mode native` execute the single shared `verify_m2_read_ack` helper. |
| 5 | Concurrency, shutdown and cutoffs | holds | SQLite queries use `contextlib.closing(sqlite3.connect(store_db))` after MCP tool completion; no locks held across I/O. |
| 6 | Authority, identity and scope | fixed here | Verifies `principal_id`, `task_id`, `delivery_id`, `repo_id`, and `skill_id` match across `skill_deliveries`, `artifact_send_attempt`, `artifact_read_ack`, and `skill_usage`. |
| 7 | Fail closed at limits and on the unknown | fixed here | Rejects `None` sections, empty/duplicate/malformed `resource_digests`, `bool` passed as `int`, or any single-field mismatch via `overall_passed`. |
| 8 | What actually left, and to whom | fixed here | Strictly isolates `4_claimed_applied` / `claimed_applied` (agent claims) from `5_observed_behavior` / `observed_behavior` (independent `check_x.py`/`check_y.py` execution). |
| 9 | The world outside the daemon | holds | Independent subprocess `check_x.py` / `check_y.py` reads `state.json` on disk rather than trusting MCP `record_outcome` claims. |
| 10 | Evidence and oracles | fixed here | Positive control + all 10 single-field X/Y corruption twins pass in `test_sp4_remed_d_m2.py`; `M3` `usage.revision_epoch` mutant killed (`rc=1`). |
| 11 | The document agrees with itself | holds | `fixture-m2-receipt.json` records `read_ack_verified: {"repo_x": true, "repo_y": true}` with disjoint `claimed_applied` and `observed_behavior` blocks on X and Y. |

---

## Verification Summary (Fixture Phase)

- **Test Seal (`v5`):** `test_lock.py check` on `1c97f1db4605e9cd3574ae6affbefcc5daffb87f` (`sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`, `310` files) -> `{"ok": true}`.
- **Static Checks:**
  - `ruff check src tests scripts` -> `All checks passed!` (`rc=0`)
  - `mypy --strict src tests/integration/test_sp4_remed_d_m2.py tests/integration/test_sp4_m2_rehearsal.py scripts/rehearse_m2.py scripts/_m2_helpers.py` -> `Success: no issues found in 365 source files` (`rc=0`)
  - `lint-imports` -> `Contracts: 2 kept, 0 broken.` (361 files, 2582 dependencies, `rc=0`)
- **Dual-Python Targeted Suites (`tests/integration/test_sp4_remed_d_m2.py` + `tests/integration/test_sp4_m2_rehearsal.py`):**
  - Python `3.14.3`: **`19 passed in 185.02s`** (`rc=0`)
  - Python `3.11.9` (`PYTHONPYCACHEPREFIX` in temp): **`19 passed in 375.75s`** (`rc=0`)
- **Fixture Receipt Regeneration:** `scripts/rehearse_m2.py --mode fixture --output docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json` -> `passed=true`, `receipt_kind="fixture"`, `o9_review_profile.receipt_kind_for_gate="fixture"`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=true`, `0` secret/private-path leaks (`9837` bytes).
- **Isolated Single-Fault Behavioral Mutants (temp copy, `PYTHONDONTWRITEBYTECODE=1`):**
  - `M1` (`F16` bypass observer channel check in `scripts/_m2_helpers.py`): **Killed (`rc=1`)** (`DID NOT RAISE any of (BrainError, RuntimeError, ValueError)`).
  - `M2` (`F17` accept `succeeded_no_candidate` in `scripts/rehearse_m2.py`): **Killed (`rc=1`)** (`passed` returned `True` instead of `False`).
  - `M3` (`F18` skip `usage.revision_epoch` check in `verify_m2_read_ack`): **Killed (`rc=1`)** (`assert True is False`).
