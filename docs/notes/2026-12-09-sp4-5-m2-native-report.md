# SP4-5 M2 Native 2-Host Windows Rehearsal & Phase-2 Minors Report

**Date:** 2026-12-09
**Base SHA (`B2`):** `6d79a59116ba85cf1533a7757e1fd466f7c4fc3d`
**Verified Code SHA (`CODE_SHA`):** `12b0c71909924ba3e0adfeae17d6363408186d9e`
**Claim Scope:** *This M2 receipt proves only the specific observed runs recorded herein; it does not establish general skill utility or broader generalization.*

---

## 1. Executive Summary

Phase 3 completed two Phase-2 deferred minors (`#401`, `#473`), built the reproducible SP4-5 M2 two-host rehearsal harness (`scripts/_m2_helpers.py`, `scripts/rehearse_m2.py`, `tests/integration/test_sp4_m2_rehearsal.py`), fixed a real O9 placeholder `command_argv` mismatch discovered during native execution, and executed both live native Windows two-host (`claude-code` OpenRouter + `codex-cli`) and deterministic `--mode fixture` M2 rehearsals against clean `CODE_SHA` `12b0c71909924ba3e0adfeae17d6363408186d9e`.

Sanitized, separately labeled receipts are committed under:
- Native run (`receipt_kind="native"`): [`docs/notes/sp4-5-m2-receipts/native-m2-receipt.json`](sp4-5-m2-receipts/native-m2-receipt.json) (`passed: true`)
- Fixture control (`receipt_kind="fixture"`): [`docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json`](sp4-5-m2-receipts/fixture-m2-receipt.json) (`passed: true`)
- Refreshed SP4-0 O9 receipts for `CODE_SHA`: [`claude-code-openrouter-o9-receipt.json`](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) (`verdict: "verified"`, 7/7 probes `ok`) and [`fixture-o9-receipt.json`](sp4-0-receipts/fixture-o9-receipt.json).

---

## 2. Host Versions, O9 Profiles, & Digests

| Component | Value / Digest (Observed) |
|---|---|
| Harness A (`claude-code`) | `2.1.337` (OpenRouter `https://openrouter.ai/api`, model `z-ai/glm-5.3-flash`) |
| Harness B (`codex-cli`) | `0.174.0` (`codex.EXE exec` connected to `superbrain.composition.shim_entry`) |
| Native O9 Receipt ID | `rcpt-sp4-o9-claude-openrouter-695eee29` (`verdict: "verified"`, 7/7 probes passed) |
| Native O9 `build_digest` | `sha256:0b7451e6b659980d68b274ebd0db53f6d6f9df8e38698a1dbc914a5a61b3c449` |
| Native O9 Receipt Digest | `sha256:70ca0b356a51eb9410e1e133df22b45744ade2fa464866580402fa1b592e6f1c` |
| Refreshed Fixture O9 Receipt | `rcpt-sp4-o9-fixture-1b16ff6b` (`receipt_digest: sha256:651dd8cd60c70bbfbe878353d14a3b082d948d4d68437a620e61cccc1a829a1e`) |
| Fixture M2 Runner Profile | `rcpt-m2-fixture-o9` (`build_digest: sha256:83931500ee5e73c3b7242ad2138844d963a198a0b1a9810a627d3f7d6cb419e6`) |

---

## 3. Native & Fixture M2 Criteria + 5-Level Evidence Table

All IDs below are taken verbatim from `native-m2-receipt.json` (`receipt_kind="native"`).

### Criterion 1: Repo X Creation -> X Use -> Y Pre-Approval Denial -> Real `skill_promote` -> Repo Y 5-Level Load

| Step / Level | Native Evidence (`native-m2-receipt.json`) | Fixture Control (`fixture-m2-receipt.json`) |
|---|---|---|
| **1a. Repo X Creation (Harness A)** | `claude-code` (`returncode=0`) created `skill_id=01a25889-f30f-7ede-92ba-bf700bcd049a` (`rev=1`, `digest=sha256:d7699fc1b1d14c45bbfd209809476e9fb103cd42c99439f56f456408dfdec483`); `check_x.py` `check_passed=true` (`state_sha256=sha256:8e6c21206e8f4687c5bc4c143b249cbfdabcc39153861e521a2fef834955c766`) | `fixture-claude-shim` created `01a2588b-ca05-70d3-bb4a-2c3a0ac02abc` (`rev=1`); `check_x.py` `check_passed=true` |
| **1b. Repo X Immediate Use (Harness B)** | `codex-cli` loaded & applied via MCP: `delivery_id=01a2588a-390e-70b2-96b1-94686bc00fde`, `served_receipt_id=01a2588a-4a60-7921-9fa1-fd3144a0d090`, `ack_id=01a2588a-6d8a-7b87-bc0c-12c1e1c9ea6e` (`usage_level=declared_applied`) | `fixture-codex-shim`: `delivery_id=01a2588b-cba9-7359-8798-77601bdc9d80`, `ack_id=01a2588b-cca7-71d9-ae54-f76933748fb9` |
| **1c. Repo Y Pre-Approval Denial** | `omitted_from_prepare_task=true`; direct `get_artifact` denied with `not_found` | `omitted_from_prepare_task=true`; direct `get_artifact` denied with `not_found` |
| **1d. Real `skill_promote` Approval** | Real `ssh-keygen` ed25519 signature over `/v2/operator/proposal/approve`: `proposal_id=skill_promote.batch.sha256:8c4d8aa5578a4926547aeb5dbc5b42b76aca6f565f9fa434fab9fed042db9193`, `status=committed`, `grant_id=01a2588a-780d-7e80-94c4-ffe8faf72261` | `status=committed`, `grant_id=01a2588b-cf38-7758-be5e-310ec7097b83` |
| **1e-L1. `selected` (Repo Y)** | `task_id=01a2588a-a84a-790f-ba00-8173941c5865`, `delivery_id=01a2588a-a852-7031-979d-4f9372c322ca`, nominated `01a25889-f30f-7ede-92ba-bf700bcd049a` (`rev=1, epoch=0`) | `task_id=01a2588b-d076-745e-8db1-8fc2af098da6`, `delivery_id=01a2588b-d08a-7387-ac88-ad7f85ece9e2` |
| **1e-L2. `served` (`ServedReceipt`)** | `served_receipt_id=01a2588a-be4a-7472-b12a-7f4b58adacee`, `read_mode=delivery`, `SKILL.md` digest `sha256:cad979205364abab37fdee41da49749bf3d9118a7ccba8a2cb25c75fc5fb1d66` | `served_receipt_id=01a2588b-d0f5-7e4a-bbcc-d3544beb1edc`, `read_mode=delivery` |
| **1e-L3. `read_ack` (`ReadAck`)** | `ack_id=01a2588a-ddce-7ed2-968f-33aaa1e7ca42` (`matched_exact_delivery=true`, matching `task_id`, `principal_id=01a25889-9c40-7cfe-91a4-620dcf555ba0`, exact `revision=1`/`epoch=0`, `resource_digests`) | `ack_id=01a2588b-d17e-79f4-9e5b-7d5228855194` (`matched_exact_delivery=true`) |
| **1e-L4. `claimed_applied`** | `usage_level=declared_applied`, `outcome_id=01a2588a-ddcd-785d-b798-cead9c4b05a9`, `applied_read_source=delivery`, `agent_messages=["PASS"]` | `usage_level=declared_applied`, `outcome_id=01a2588b-d17e-79f3-a2e0-1c0785b66fc4` |
| **1e-L5. `observed_behavior`** | `check_y_passed=true` (`stdout="CHECK_PASS"`, `state_sha256=sha256:8e6c21206e8f4687c5bc4c143b249cbfdabcc39153861e521a2fef834955c766`) | `check_y_passed=true` |

### Criteria 2–5: Controls, Variant Coexistence, & Killed-Session Review

| Criterion | Native Result (`native-m2-receipt.json`) | Fixture Result (`fixture-m2-receipt.json`) |
|---|---|---|
| **2. Disconnect after serve** | `status="served_only"`, `counted_as_loaded=false`, `valid_read_ack=false`, `served_receipt_id=01a2588a-ea7e-7498-b385-fc680b18464e` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks 2->2`) | `status="served_only"`, `counted_as_loaded=false`, `valid_read_ack=false` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks 2->2`) |
| **3. Local file same-digest control** | `codex-cli` read local `SKILL.md` with identical digest `sha256:cad97920...` (`digest_equal=true`, `control_check_passed=true`); `status="local_file_not_brain_delivery"`, `counted_as_brain_loaded=false` (`counts_before == counts_after == 5/3/2`) | `status="local_file_not_brain_delivery"`, `digest_equal=true`, `counted_as_brain_loaded=false` |
| **4. Variant coexistence & pin isolation** | Harness B created alternative variant `var-a6eb007a83` (`skill_id=01a2588b-60b4-7890-b26a-e244e5612c23`, `rev=2`, `scope="project"`); `pin_preserved=true` (Repo X remained pinned to owner `01a25889-f30f-7ede-92ba-bf700bcd049a`), `usage_by_variant` recorded `read_ack_count=2` for `default` (`owner`) and `read_ack_count=1` for `var-a6eb007a83` (`project`) | `pin_preserved=true`, separated usage rows (`default` `read_ack_count=2`, `var-5a27826099` `read_ack_count=1`) |
| **5. Killed session mid-task -> post-session review** | `claude.EXE` (`os_pid=14040`) killed after `prepare_task` `tool_result` (`saw_prepare_before_kill=true`, `returncode=1`, `task_id=01a2588b-8962-7457-9dd4-3c99e0c911ab`); session transitioned to `in_progress_unknown`. Live daemon worker spawned `GuardedReviewRunner` with verified O9 `claude-openrouter` profile (`review_job_id=01a2588b-8cc2-7337-94de-167a6e76f547`); `z-ai/glm-5.3-flash` output failed strict JSON schema parsing -> fail-closed `window_status="discarded"`, `terminal_reason="parse_error"`, `result_skill_id=null`, recording `branch_taken="skill_review_pending_fallback"` with zero unverified skill written. | Primary killed-session branch settled `window_status="succeeded_draft"` (`branch_taken="post_session_review_draft"`, `result_skill_id=01a2588b-ddac-7b9d-be20-5545574b89ce`). Alternate fixture control (`fixture_alternate_review_branch`) verified `branch_taken="skill_review_pending_fallback"`, `cancelled_window_reason="profile_unverified"`, `"skill_review_pending"` in `degraded_codes`, `seam_present=true`. |

---

## 4. Phase-2 Deferred Minors & Native Defect Resolved

1. **Minor `#401` (Daemon review worker + `SkillPromotionService` wiring):**
   - Wired `step_skill_review_worker` into `src/superbrain/composition/_daemon_session_work.py` (`step_owner_work`) calling `run_daemon_review_worker_step` only when `review_worker_enabled` and a `JobState.QUEUED` `skill_review` job exists.
   - Wired `build_default_skill_promotion_service` and `reconcile_skill_promotions_for_runtime` into `src/superbrain/composition/_daemon_handoff_factory.py`, `daemon_entry.py`, and `_daemon_restore.py`.
2. **Minor `#473` (`VerifiedOperatorPromotionProof` final type sealing):**
   - Marked `VerifiedOperatorPromotionProof` `@final` with `__init_subclass__` raising `TypeError`, tightened `_mint` (`cls is not VerifiedOperatorPromotionProof`), and replaced `isinstance` checks with `type(...) is VerifiedOperatorPromotionProof` in `src/superbrain/application/_skill_promotion_eval.py` and `_skill_promotion_operator.py`.
3. **Native M2 Defect Fixed (`command_argv` placeholder mismatch):**
   - Live native M2 revealed that `domain/improvement/review_input.py:verify_review_profile_receipt` checked literal `rfp.command_argv == cfp.command_argv`, rejecting sanitized SP4-0 native receipts (`<USER_HOME>/.local/bin/claude.exe`, `<ISOLATED_SETTINGS_JSON>`, `<EMPTY_MCP_JSON>`) against concrete `AuthorizedProfileBinding` paths.
   - Added pure dependency-injected `command_argv_matcher` on `verify_review_profile_receipt`, `ReviewLiveContext`, and `SkillReviewService`, wired in `composition/_daemon_handoff_factory.py` to `match_receipt_command_argv` while keeping pure domain equality as the fail-closed default and preserving all `import-linter` boundaries.

---

## 5. RED -> GREEN -> Isolated Mutants Verification

### RED -> GREEN Evidence
- `#473`: `test_sp4_4_operator_proof_forbids_subclassing_and_requires_exact_type` failed **RED** (`Failed: DID NOT RAISE TypeError`) before sealing, then passed **GREEN** (`1 passed`).
- `#401`: `test_sp4_daemon_worker_loop_executes_and_settles_queued_skill_review` failed **RED** before wiring `step_skill_review_worker`, then passed **GREEN** (`1 passed`).
- O9 matcher fix: `test_verify_review_profile_receipt_accepts_placeholder_command_argv_matcher` verifies fail-closed rejection (`command_argv_changed`) without matcher and acceptance with injected matcher.
- SP4-5 M2 harness: `tests/integration/test_sp4_m2_rehearsal.py` verifies fail-closed `--mode native` without `--owner-approved`, path/secret sanitization, and all 5 M2 criteria + controls in `--mode fixture`.

### Isolated Single-Fault Behavioral Mutants (Temp Copies, `PYTHONDONTWRITEBYTECODE=1`)

| Mutant | Fault Injected | Targeted Test | Result |
|---|---|---|---|
| `m1_daemon_worker_skip` | Disable `step_skill_review_worker` gate (`if True: return False`) in `_daemon_session_work.py` | `test_sp4_daemon_worker_loop_executes_and_settles_queued_skill_review` | **Killed (`rc=1`)** |
| `m2_proof_subclass_bypass` | Replace `TypeError` in `VerifiedOperatorPromotionProof.__init_subclass__` with `pass` in `_skill_promotion_eval.py` | `test_sp4_4_operator_proof_forbids_subclassing_and_requires_exact_type` | **Killed (`rc=1`)** |
| `m3_argv_matcher_ignored` | Ignore `command_argv_matcher` in `verify_review_profile_receipt` (`review_input.py`) | `test_verify_review_profile_receipt_accepts_placeholder_command_argv_matcher` | **Killed (`rc=1`)** |
| `m4_native_approval_bypass` | Disable `--owner-approved` gate (`if False:`) in `scripts/rehearse_m2.py` | `test_rehearse_m2_native_refuses_without_owner_approval` | **Killed (`rc=1`)** |

### Static Gates & Dual-Python Verification
- `uv run ruff check src tests scripts`: **All checks passed**
- `uv run mypy --strict src tests scripts`: **Success: no issues found in 666 source files**
- `uv run lint-imports`: **2 kept, 0 broken** (359 files, 2557 dependencies)
- `src/**/*.py <= 600` LOC guard: **0 files > 600 LOC**
- Dual-Python targeted suite (`test_imports.py`, `test_remediation_i2_os01.py`, `test_t9_ci_seal.py`, `test_sp4_m2_rehearsal.py`, `test_sp4_review_commit_restore.py`, `test_sp4_skill_promotion.py`):
  - **Python 3.14.3 (`uv run pytest`):** `598 passed in 753.66s (0:12:33)` (`rc=0`)
  - **Python 3.11.9 (`venv311`):** `598 passed in 965.42s (0:16:05)` (`rc=0`)

---

## 6. Eleven-Lens Pre-Review Audit

| # | Lens | Status | Evidence / Reason |
|---|---|---|---|
| 1 | **Boundary & Invariant Completeness** | Holds | Checked `VerifiedOperatorPromotionProof` subclassing (`__init_subclass__`), `_mint` (`cls is not ...`), and `type(...) is` in both `_skill_promotion_eval.py` and `_skill_promotion_operator.py`; checked `verify_review_profile_receipt` both with and without `command_argv_matcher`. |
| 2 | **Sibling & Variant Consistency** | Holds | Audited both `verify_review_profile_receipt` call sites (`review_input.py`, `_skill_review_preflight.py`), both `build_live_context` sites (`live_prep` and `live_send` in `_skill_review_exec.py`), and both `build_operator_service` and `rebind_authorities` in `daemon_entry.py` / `_daemon_restore.py`. |
| 3 | **State, Lifecycle & Concurrency** | Holds | `step_skill_review_worker` gates on `_can_start_claimed_job()` and `JobState.QUEUED` before acquiring leases/executing; `skill_promotion` reconciled on startup and restore; Criterion 5 killed session transitions to `IN_PROGRESS_UNKNOWN` before review scan. |
| 4 | **Failure, Timeout & Recovery Paths** | Holds | Native Criterion 5 tested fail-closed `parse_error` settlement (`discarded`, no bogus skill written); fixture control tested `profile_unverified` (`cancelled`, `skill_review_pending` wire seam); disconnect tested `served_only` with zero `ReadAck`. |
| 5 | **Security, Trust Boundaries & Auth** | Holds | Operator promotion requires real `ssh-keygen` ed25519 signature + `VerifiedOperatorPromotionProof` exact-type token; O9 native review enforces `GuardedReviewRunner` with pinned executables/configs and Win32 Job containment; local-file same-digest control verifies no `ReadAck` without MCP `Delivery`; all receipts redacted for `<USER_HOME>`, `<WORK_DIR>`, and tokens. |
| 6 | **Persistence, Wire Contracts & Schema** | Holds | Verified all 5 evidence levels against actual SQLite schema tables (`skill_deliveries`, `artifact_send_attempt`, `artifact_read_ack`, `skill_usage`, `skill_usage_events`, `skill_pins`) and MCP v2 schema (`idempotency_key` 16-128 chars, UTF-8 byte digests); no DB migrations added. |
| 7 | **Architecture & Layer Discipline** | Holds | Injected `match_receipt_command_argv` from `composition` into `application`/`domain` via callable port (`command_argv_matcher`), preserving `domain -> adapters` isolation (`lint-imports`: 2 kept, 0 broken); all `src/**/*.py <= 600` LOC. |
| 8 | **De-duplication & Simplicity** | Holds | Reused existing `run_daemon_review_worker_step`, `match_receipt_command_argv`, `OperatorEndpointClient`, `GuardedReviewRunner`, and shared `_m2_helpers.py` functions (`_run_fixture_skill_roundtrip`, `write_client_profile`, `McpStdioClient`). |
| 9 | **Test Quality & Anti-Mock Discipline** | Holds | Real daemon, real `shim_entry` MCP stdio subprocesses, real `ssh-keygen`, real `claude.EXE` (`2.1.337`) + `codex.EXE` (`0.174.0`), dual-Python 3.14.3 + 3.11.9 runs, and 4/4 isolated single-fault behavioral mutants killed. |
| 10 | **Documentation, Hygiene & Diff Discipline** | Holds | Sanitized all receipts/report (`0` private paths or secrets); `git checkout -- graphify-out/` before commit; `.verification/task9-seal.json` untouched; `claim_scope` explicitly states non-overclaiming. |
| 11 | **Environment, Cross-Platform & CI Parity** | Holds | Win32 ACLs verified via `%LOCALAPPDATA%\superbrain-tests` / `trusted_tmp`; `--mode native` fails closed on non-Win32 (`rc=3`) and without `--owner-approved` (`rc=2`); `--mode fixture` runs deterministically cross-platform; dual-Python (`3.14.3` & `3.11.9`) parity verified. |
