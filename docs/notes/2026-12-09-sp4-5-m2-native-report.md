# SP4-5 M2 Native 2-Host Windows Rehearsal & Phase-2 Minors Report (R2)

**Date:** 2026-12-09
**Base SHA (`B2`):** `6d79a59116ba85cf1533a7757e1fd466f7c4fc3d`
**Verified Code SHA (`CODE_SHA`):** `70dbf90c491555eeb9f9b13bebc24d055d421e95`
**Claim Scope:** *This M2 receipt proves only the specific observed runs recorded herein; it does not establish general skill utility or broader generalization.*

---

## 1. Executive Summary

Phase 3 completed two Phase-2 deferred minors (`#401`, `#473`), built the reproducible SP4-5 M2 two-host rehearsal harness (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, `tests/integration/test_sp4_m2_rehearsal.py`), resolved the Round-1 O9 placeholder `command_argv` mismatch plus all 4 Important Stage-2 findings (`#491`) and 1 Minor note, and executed both live native Windows two-host (`claude-code` OpenRouter + `codex-cli`) and deterministic `--mode fixture` M2 rehearsals against clean `CODE_SHA` `70dbf90c491555eeb9f9b13bebc24d055d421e95`.

Sanitized, separately labeled receipts are committed under:
- Native run (`receipt_kind="native"`): [`docs/notes/sp4-5-m2-receipts/native-m2-receipt.json`](sp4-5-m2-receipts/native-m2-receipt.json) (`passed: true`)
- Fixture control (`receipt_kind="fixture"`): [`docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`](sp4-5-m2-receipts/fixture-m2-receipt.json) (`passed: true`)
- Refreshed SP4-0 O9 receipts for `CODE_SHA`: [`claude-code-openrouter-o9-receipt.json`](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) (`verdict: "verified"`, 7/7 probes `ok`) and [`fixture-o9-receipt.json`](sp4-0-receipts/fixture-o9-receipt.json) (`verdict: "verified"`, 7/7 probes `ok`).

---

## 2. Host Versions, O9 Profiles, & Digests

| Component | Value / Digest (Observed) |
|---|---|
| Harness A (`claude-code`) | `2.1.337` (OpenRouter `https://openrouter.ai/api`, model `z-ai/glm-5.3-flash`) |
| Harness B (`codex-cli`) | `0.174.0` (`codex.EXE exec` connected to `superbrain.composition.shim_entry`) |
| Native O9 Receipt ID | `rcpt-sp4-o9-claude-openrouter-51964c10` (`verdict: "verified"`, 7/7 probes passed) |
| Native O9 `build_digest` | `sha256:426a392c30891b3d65040be31cf98749cfe5218ba0b43ed50a763f657617fa12` |
| Native O9 Receipt Digest | `sha256:dc7d4e5ee5b1950586c566d7ec22a0fbbe5c93cd92e3c76163b12ea485be88dc` |
| Refreshed Fixture O9 Receipt | `rcpt-sp4-o9-fixture-5810239f` (`receipt_digest: sha256:8c8bd5b61c3fe6cddb47fcdf74637ce7b7e2bd0e8cbcdc4490e5be1219f7d076`) |
| Fixture M2 Runner Profile | `rcpt-m2-fixture-synthetic-o9` (`receipt_kind_for_gate: "synthetic_native_for_fixture_control"`, `build_digest: sha256:83931500ee5e73c3b7242ad2138844d963a198a0b1a9810a627d3f7d6cb419e6`) |

---

## 3. Native & Fixture M2 Criteria + 5-Level Evidence Table

All IDs below are taken verbatim from `native-m2-receipt.json` (`receipt_kind="native"`) and `fixture-m2-receipt.json` (`receipt_kind="fixture"`).

### Criterion 1: Repo X Creation -> X Use -> Y Pre-Approval Denial -> Real `skill_promote` -> Repo Y 5-Level Load

| Step / Level | Native Evidence (`native-m2-receipt.json`) | Fixture Control (`fixture-m2-receipt.json`) |
|---|---|---|
| **1a. Repo X Creation (Harness A)** | `claude-code` (`returncode=0`) created `skill_id=01a25975-1192-7ee2-8e1d-14416b151d8c` (`rev=1`, `digest=sha256:d7699fc1b1d14c45bbfd209809476e9fb103cd42c99439f56f456408dfdec483`); `check_x.py` `check_passed=true` (`state_sha256=sha256:8e6c21206e8f4687c5bc4c143b249cbfdabcc39153861e521a2fef834955c766`) | `fixture-claude-shim` created `01a25aeb-eec7-72cd-baa4-77003df8db14` (`rev=1`); `check_x.py` `check_passed=true` |
| **1b. Repo X Immediate Use (Harness B)** | `codex-cli` loaded & applied via MCP: `delivery_id=01a25975-5e4f-7456-947e-516cd6689d35`, `served_receipt_id=01a25975-7236-7236-92a1-e688afeb498b`, `ack_id=01a25975-9b11-7766-976e-93571fc56ede` (`usage_level=declared_applied`) | `fixture-codex-shim`: `delivery_id=01a25aeb-f26f-764c-8e91-7090e988e16b`, `ack_id=01a25aeb-f36e-7b13-989a-d7201a8b54a8` |
| **1c. Repo Y Pre-Approval Denial** | `omitted_from_prepare_task=true`; direct `get_artifact` denied with `not_found` | `omitted_from_prepare_task=true`; direct `get_artifact` denied with `not_found` |
| **1d. Real `skill_promote` Approval** | Real `ssh-keygen` ed25519 signature over `/v2/operator/proposal/approve`: `proposal_id=skill_promote.batch.sha256:871561eb67e5294e75be1f3f8df5ca8dc1c101289deb627c695e92906d430026`, `status=committed`, `grant_id=01a25975-a5d4-788e-98a6-36aeb6742150` | `status=committed`, `grant_id=01a25aeb-f697-7e9e-a99d-64a96f32c757` |
| **1e-L1. `selected` (Repo Y)** | `task_id=01a25975-d2f1-78ee-be7e-3b372ce8db09`, `delivery_id=01a25975-d2fa-749d-a0b8-a508f3872a42`, nominated `01a25975-1192-7ee2-8e1d-14416b151d8c` (`rev=1, epoch=0`) | `task_id=01a25aeb-f810-7c11-95dc-2f8c6dc8aeb4`, `delivery_id=01a25aeb-f824-7bd6-b35c-60d14fe39993` |
| **1e-L2. `served` (`ServedReceipt`)** | `served_receipt_id=01a25975-e4be-7acd-9331-eaa639ca4513`, `read_mode=delivery`, `SKILL.md` digest `sha256:cad979205364abab37fdee41da49749bf3d9118a7ccba8a2cb25c75fc5fb1d66` | `served_receipt_id=01a25aeb-f8a3-7367-b9bb-9ce09325a841`, `read_mode=delivery` |
| **1e-L3. `read_ack` (`ReadAck`)** | `ack_id=01a25976-1693-7be5-b63c-55f0be800cac` (`matched_exact_delivery=true`, matching `task_id`, `principal_id=01a25974-a4a8-72b1-b6a8-e5af1d42de3b`, exact `revision=1`/`epoch=0`, `resource_digests`) | `ack_id=01a25aeb-f93f-7a7c-b37a-9a2479ed50bb` (`matched_exact_delivery=true`) |
| **1e-L4. `claimed_applied`** | `usage_level=declared_applied`, `outcome_id=01a25976-1693-7be4-a895-1fae5e11ff76`, `applied_read_source=delivery`, `agent_messages=["PASS"]` | `usage_level=declared_applied`, `outcome_id=01a25aeb-f93e-7521-99c4-18214bc5a3f5` |
| **1e-L5. `observed_behavior`** | `check_y_passed=true` (`stdout="CHECK_PASS"`, `state_sha256=sha256:d69387f145308564e32dccf094a65ad5ddfcbc2bbc3bec9e581ff83fb0424293`) | `check_y_passed=true` |

### Criteria 2–5: Controls, Variant Coexistence, & Killed-Session Review

| Criterion | Native Result (`native-m2-receipt.json`) | Fixture Result (`fixture-m2-receipt.json`) |
|---|---|---|
| **2. Disconnect after serve** | `status="served_only"`, `counted_as_loaded=false`, `valid_read_ack=false`, `served_receipt_id=01a25976-260c-72fd-8f0c-de45aa2f8332` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks 2->2`) | `status="served_only"`, `counted_as_loaded=false`, `valid_read_ack=false` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks 2->2`) |
| **3. Local file same-digest control** | `codex-cli` read local `SKILL.md` with identical digest `sha256:cad97920...` (`digest_equal=true`, `control_check_passed=true`); `status="local_file_not_brain_delivery"`, `counted_as_brain_loaded=false` (`counts_before == counts_after == 5/3/2`) | `status="local_file_not_brain_delivery"`, `digest_equal=true`, `counted_as_brain_loaded=false` |
| **4. Variant coexistence & pin isolation** | Harness B created alternative variant `var-3d7fa66018` (`skill_id=01a25976-b230-7b53-a39b-4333dc7bc40a`, `rev=2`, `scope="project"`); `pin_preserved=true` (Repo X remained pinned to owner `01a25975-1192-7ee2-8e1d-14416b151d8c`), `usage_by_variant` recorded `read_ack_count=2` for `default` (`owner`) and `read_ack_count=1` for `var-3d7fa66018` (`project`) | `pin_preserved=true`, separated usage rows (`default` `read_ack_count=2`, `var-5efe56d36f` `read_ack_count=1`) |
| **5. Killed session mid-task -> post-session review** | `claude.EXE` (`os_pid=10180`, `claude_session_id="ab0d872b-fd82-4614-b68a-e3e3231ddb86"`) killed after `prepare_task` `tool_result` (`saw_prepare_before_kill=true`, `returncode=1`, `task_id=01a25976-dee6-7b1c-a56a-a1d022bb38f5`); driver bound the killed host's live `claude_session_id` + pre-kill `mcp__superbrain__prepare_task` event (`capture_provenance="live_killed_host_stream_bound_by_driver"`); session transitioned to `in_progress_unknown`. Background `DaemonReviewWorker` spawned `GuardedReviewRunner` (`review_job_id=01a25976-e24e-77f7-8561-f632eae1d92c`, model `z-ai/glm-5.3-flash`); real `claude.EXE` returned valid `skill_review_output_v1` JSON settling as `window_status="succeeded_no_candidate"`, `branch_taken="post_session_review_no_candidate"`, `terminal_reason=null`. | Primary killed-session branch settled `window_status="succeeded_draft"` (`branch_taken="post_session_review_draft"`, `capture_provenance="fixture_driver_seeded_session"`, `result_skill_id=01a25aec-080a-7737-a87e-85a778c6ba2c`). Alternate fixture control (`fixture_alternate_review_branch`) verified `branch_taken="skill_review_pending_fallback"`, `pending_or_cancelled_reason="profile_unverified"` (via `ReviewReceiptKind.FIXTURE` admission rejection), `"skill_review_pending"` in `degraded_codes`, `seam_present=true`. |

---

## 4. Phase-2 Deferred Minors & Stage-2 Finding Remediations

1. **Minor `#401` + Stage-2 Finding #3 (Non-blocking `DaemonReviewWorker`):**
   - Split `execute_review_job_op` into `prepare_review_job_op`, off-thread `run_prepared_review_subprocess`, and owner-thread `finalize_review_job_op` across `src/superbrain/application/_skill_review_exec.py` & `_skill_review_finish.py`.
   - Added `DaemonReviewWorker` (`src/superbrain/composition/_daemon_review_worker.py`) wired into `_daemon_session.py`, `_daemon_session_work.py`, and `daemon_entry.py`: executes `ReviewRunnerPort.run` off the daemon owner thread and wakes `owner_wake()` on completion, with generation fencing across `rebind_after_restore` and clean `begin_stop` / `join` / `discard_on_teardown`.
   - Verified in `test_sp4_daemon_worker_loop_executes_and_settles_queued_skill_review` that an unrelated `get_health` bridge call succeeds immediately while the background review runner is blocked on a `threading.Event`.
2. **Minor `#473` (`VerifiedOperatorPromotionProof` final type sealing):**
   - Sealed `VerifiedOperatorPromotionProof` (`@final`, `__init_subclass__` `TypeError`, exact `type(...) is`) in `_skill_promotion_eval.py` & `_skill_promotion_operator.py`.
3. **Stage-2 Finding #1 + Round-1 `command_argv_matcher`:**
   - Added `_extract_review_output_json_bytes` in `_claude_stream.py` and `_format_runtime_review_prompt` in `review_profile.py` (only on non-custom real `claude-code` spawns) so `claude.EXE` returns strict `skill_review_output_v1` JSON without altering `domain/improvement/review_input.py`'s canonical outbound payload.
   - Tightened `rehearse_m2.py` Criterion 5 validation so only `succeeded_draft`/`succeeded_patch`/`succeeded_no_candidate` or `cancelled` with `"skill_review_pending" in degraded_codes` pass; `discarded`/`parse_error` fails closed.
4. **Stage-2 Finding #2 (Killed-session provenance):**
   - `run_claude_kill_mid_task` extracts real `claude_session_id` and `pre_kill_tool_uses` from `claude.EXE` `stream-json`; `_execute_killed_session_review` binds that real session ID and explicitly records `capture_provenance` (`"live_killed_host_stream_bound_by_driver"` vs `"fixture_driver_seeded_session"`).
5. **Stage-2 Finding #4 + Minor (Extended redaction & synthetic O9 label):**
   - `redact_text` scrubs OpenRouter/API keys, Super-brain bearer tokens, `Bearer ...` headers, and arbitrary Windows/POSIX user home paths, plus env/OpenRouter config tokens; `_make_fixture_driver_o9_receipt` accepts explicit `receipt_kind` (using `ReviewReceiptKind.FIXTURE` in `_run_fixture_pending_fallback_control` and marking `"receipt_kind_for_gate": "synthetic_native_for_fixture_control"` in positive fixture runs).

---

## 5. RED -> GREEN -> Isolated Mutants & Dual-Python Verification

### Isolated Single-Fault Behavioral Mutants (Temp Copies, `PYTHONDONTWRITEBYTECODE=1`)

| Mutant | Fault Injected | Targeted Test | Result |
|---|---|---|---|
| `m1_review_worker_disabled` | Force `DaemonReviewWorker.step` skip (`or True`) in `_daemon_review_worker.py` | `test_sp4_daemon_worker_loop_executes_and_settles_queued_skill_review` | **Killed (`rc=1`)** (`daemon review worker never entered background runner`) |
| `m2_proof_subclass_bypass` | Replace `TypeError` in `VerifiedOperatorPromotionProof.__init_subclass__` with `pass` in `_skill_promotion_eval.py` | `test_sp4_4_operator_proof_forbids_subclassing_and_requires_exact_type` | **Killed (`rc=1`)** (`DID NOT RAISE TypeError`) |
| `m3_argv_matcher_ignored` | Ignore `command_argv_matcher` in `verify_review_profile_receipt` (`review_input.py`) | `test_verify_review_profile_receipt_accepts_placeholder_command_argv_matcher` | **Killed (`rc=1`)** (`command_argv_changed`) |
| `m4_claude_unwrap_disabled` | Disable `skill_review_output_v1` unwrap in `_claude_stream.py` | `test_claude_stream_unwraps_skill_review_output_and_formats_prompt` | **Killed (`rc=1`)** (`None is not None`) |

### Static Gates & Dual-Python Verification (`CODE_SHA` `70dbf90c491555eeb9f9b13bebc24d055d421e95`)
- `uv run ruff check src tests scripts`: **All checks passed**
- `uv run mypy --strict src tests scripts`: **Success: no issues found in 668 source files**
- `uv run lint-imports`: **2 kept, 0 broken** (361 files, 2582 dependencies)
- `src/**/*.py <= 600` LOC guard: **0 files > 600 LOC**
- `test_sp4_review_host_profile.py -k "stream_output or o9_output_contract or custom_spawn"`: **1 passed in 1.69s**
- Dual-Python targeted suite (`test_imports.py`, `test_remediation_i2_os01.py`, `test_t9_ci_seal.py`, `test_sp4_m2_rehearsal.py`, `test_sp4_review_commit_restore.py`, `test_sp4_skill_promotion.py`):
  - **Python 3.14.3 (`uv run pytest`):** `590 passed` (`#503` observed `845.62s` for the 6-file set; `rc=0`)
  - **Python 3.11.9 (`venv311`, `PYTHONPYCACHEPREFIX`):** `590 passed` (`#503` observed `861.82s` for the 6-file set; `rc=0`)

---

## 6. Eleven-Lens Pre-Review Audit (Fix Note Matrix)

| # | Lens | Status | Evidence / Reason |
|---|---|---|---|
| 1 | **Boundary & Invariant Completeness** | Fixed here | Enforced strict Criterion 5 outcomes (no `parse_error` masquerading as `skill_review_pending_fallback`), `@final` + `type(...) is` on operator proof, and `command_argv_matcher` fail-closed default. |
| 2 | **Sibling & Variant Consistency** | Holds | Checked both `verify_review_profile_receipt` callers (`review_input.py`, `_skill_review_preflight.py`), both `start`/`finish` sync (`execute_review_job_op`) & async (`DaemonReviewWorker`) paths, both `native` & `fixture` receipts, and all token/path redaction targets. |
| 3 | **State, Lifecycle & Concurrency** | Fixed here | `DaemonReviewWorker` isolates blocking `ReviewRunnerPort.run` onto a daemon thread with `_generation` fence across `rebind_after_restore` and `begin_stop`, waking `owner_wake()`, joining on `join_worker`, and freeing `ExitStack` safely after thread exit. |
| 4 | **Failure, Timeout & Recovery Paths** | Holds | Verified non-blocking bridge `get_health` while review blocks; native Criterion 5 verified genuine `succeeded_no_candidate`; fixture control verified `ReviewReceiptKind.FIXTURE` admission rejection (`skill_review_pending`); disconnect verified `served_only` with 0 `ReadAck`. |
| 5 | **Security, Trust Boundaries & Auth** | Fixed here | `redact_text` scrubs literal + regex API/OpenRouter/bearer tokens and arbitrary Windows/POSIX user home paths even in `agent_messages`/`stdout`; `_extract_review_output_json_bytes` runs inside pinned scratch parity verification; `_format_runtime_review_prompt` only augments real `claude-code` `skill_review_input_v1` prompts. |
| 6 | **Persistence, Wire Contracts & Schema** | Holds | All 5 levels verified against SQLite (`skill_deliveries`, `artifact_send_attempt`, `artifact_read_ack`, `skill_usage`, `skill_usage_events`, `skill_pins`) and MCP v2 schema; `domain` `outbound_bytes` untouched. |
| 7 | **Architecture & Layer Discipline** | Holds | `_skill_review_finish.py` & `_daemon_review_worker.py` respect `import-linter` (`2 kept, 0 broken`, 361 files); every `src/**/*.py <= 600` LOC. |
| 8 | **De-duplication & Simplicity** | Holds | Shared `_build_worker_review_service` between `prepare_daemon_review_worker_run` and `run_daemon_review_worker_step`; `execute_review_job_op` composes `prepare_review_job_op` + `run_prepared_review_subprocess` + `finalize_review_job_op` cleanly. |
| 9 | **Test Quality & Anti-Mock Discipline** | Holds | Real live `claude.EXE` (`2.1.337`) + `codex.EXE` (`0.174.0`) + `ssh-keygen`, non-blocking `threading.Event` daemon concurrency test, dual-Python `590/590` parity, and `4/4` isolated behavioral mutants killed (`rc=1`). |
| 10 | **Documentation, Hygiene & Diff Discipline** | Holds | Sanitized receipts & report (`0` leaks); `git checkout -- graphify-out/` before commits; `.verification/task9-seal.json` untouched; explicit `claim_scope` and `capture_provenance` disclosures. |
| 11 | **Environment, Cross-Platform & CI Parity** | Holds | Win32 ACLs via `%LOCALAPPDATA%\superbrain-tests` / `trusted_tmp`; `--mode native` fails closed on non-Win32 (`rc=3`) & missing `--owner-approved` (`rc=2`); Py `3.14.3` & `3.11.9` parity verified (`590/590`). |
