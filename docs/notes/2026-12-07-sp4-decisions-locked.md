# SP4 Owner-Locked §19 Decisions, Digests & Runtime Interfaces (`2026-12-07`)

**Status:** **LOCKED** (Owner decisions ratified `2026-12-07`, superseding the `proposed` §19 table in [`2026-12-05-sp4-0-o9-and-decisions.md`](2026-12-05-sp4-0-o9-and-decisions.md)).
**Phase:** SP4 Phase 1 (`SP4-1` Unified Admission, Single Slot, Daily Quota Accounting & Shared Store `v14` / Policy `v11` Schema/Restore Foundation).

---

## 1. Pinned Commits, Contract Digests & Schema Versions

| Artifact / Pin | Value / Digest | Notes |
|---|---|---|
| SP3 final commit | `4f39930` | Upstream SP3 skill loop & usage/delivery baseline |
| SP4-0 + SP3 merged baseline (`B0`) | `3581ba0977014ce9b0033a203235bbb2ac44666f` (`3581ba0`) | Clean `SP3-6` + `SP4-0` + `SP4-2`/`SP4-4` fixtures + `graphify-out/` |
| Wire contract (`schemas/mcp-tools-v2.json`) | `sha256:109906c1da27b9a35af6bd4a7ae374c83e769e81d30674d7baadcbe267db0b46` | **Frozen / immutable** across SP4-1 |
| Shared store schema (`brain.db`) | `v14` (`min_reader_version = 14`, `KERNEL_STORE_MIGRATIONS`) | Shared across SP4-1..SP4-3 & SP4-4 (no second bump in Phase 2) |
| Policy store schema (`policy.db`) | `v11` (`min_reader_version = 11`, `KERNEL_POLICY_MIGRATIONS`) | Enforces `store_schema = policy_schema + 3` restore/open fence |
| O9 clean build digest (`CODE_SHA=600c5ce`) | `sha256:a633fc6ac225eebbe3e5a0c7a9465f544881eb2252aca844c265a8bc6839966e` | Observer channel `sp4-o9-local-observer-v1` |

### Pinned O9 Host Receipt Verdicts (`win32`, `sp4-o9-local-observer-v1`)

| Host Profile | Receipt Kind | Live Verdict | Receipt / Profile Digest | Runtime Policy |
|---|---|---|---|---|
| `fixture-runner` (`1.0.0`, `win32`) | `fixture` | `verified` only if `allow_fixture=True`; **`GuardedReviewRunner` rejects** (`fixture_receipt_not_allowed`, 0 spawns) | [`fixture-o9-receipt.json`](sp4-0-receipts/fixture-o9-receipt.json) · `rcpt-sp4-o9-fixture-2b0b2c38` · `sha256:967a1218da3883d437e4886aeeb69d36c0e8d5f2e97acf1b36cfa931293bd5a3` | Non-production self-check only |
| `claude-code` `2.1.337` · OpenRouter (`win32`) | `native` | **`verified`** (`7/7` probes pass; `deadline_cleanup`: `ok_win32_job_resumed_contained_n2`) | [`claude-code-openrouter-o9-receipt.json`](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) · `rcpt-sp4-o9-claude-openrouter-465cdb35` · `receipt_digest=sha256:cefe553ac97fcfcf42a7cbf15444d33ef5257edfdd6ccc7351d13463201358c5` · `profile_config_digest=sha256:51f1fdbe4b2126e73ad6abb39f1a57875fdcb4c8dd6cb7042fc436fc6b3943bb` | Admitted when profile/observer/TTL/binding match live runtime |
| `codex-cli` `0.174.0` (`win32`) | `native` | **`unsupported`** (`probe_failed`: `3/7` pass, `shell_tool_executed`, outside read/write & env probes errored) | [`codex-cli-o9-receipt.json`](sp4-0-receipts/codex-cli-o9-receipt.json) · `rcpt-sp4-o9-codex-cli-635a8dda` · `receipt_digest=sha256:78c3a538b21e5de5b5084b14be74ad53c6990c8a32bec3efa86ef9b48d54a5f3` · `profile_config_digest=sha256:3425e18b87b57a7f67f82d7dc32a19ed521c6905e8951803e1583c60911b229d` | Blocked (`0` spawns) |
| `claude-code` `2.1.337` · Direct Anthropic (`win32`) | none | **`unknown`** (`not_probed_not_authorized`) | Not issued (isolated `provider_endpoint_digest` & `account_digest`) | Blocked (`0` spawns) |

---

## 2. Locked §19 Owner Decisions (`2026-12-07`)

| # | Decision Area | Locked Rule & Constants | Fail-Closed / Fallback Behavior |
|---|---|---|---|
| **1** | **O9 Profile & Receipt Pinning** | Pin `ReviewProfileFingerprint(os_name, harness_id, host_version, command_argv, profile_config_digest, recipient_profile)` with zero `"unknown"` fields. `GuardedReviewRunner` accepts `native` receipts only. Separate `claude-code/openrouter` vs `claude-code/anthropic-direct`. Default receipt TTL = **`604800s` (7 days)** (`DEFAULT_RECEIPT_MAX_AGE_S = 604800`). | Any version/argv/config/observer drift or expiry resets state immediately to `unknown` (`0` spawns) and surfaces `skill_review_pending(reason="profile_unverified")`. |
| **2** | **Review Window & W2 Trigger** | Eligible material comes from `CaptureEventRecord` & filtered `handoff` in `(task_id, session_ref)` (`SP4-1` queries exposed `CaptureEventRecord` via `session_task_events`/`capture_exposure`; `SP4-2` adds filtered `handoff` review-input assembly) with verified `exposure_evidence == sent_to_recipient` and `(event_ref, digest, segment_id, verified_model_call)`. Canonical order `(sequence, event_id)` (tie-break `item_id`). Window digest = SHA-256 of canonical JSON `{"schema_version": 1, "task_id": ..., "session_ref": ..., "event_refs": [...]}`. **W2** (`max_windows = 2`) opens **only** after W1 ends `discarded`, the task slot is free (`active_job_id IS NULL`), the session remains eligible (`ended` or `in_progress_unknown`), and `set(W2) - set(W1)` is non-empty **and** contains an `error_fixed` or `user_correction` signal. | While W1 is `queued`/`leased`/`running`, W2 waits; if W1 ended `succeeded_*` or `cancelled`, or if `set(W2) - set(W1)` lacks a qualifying signal, no W2 job is admitted. |
| **3** | **Prompt, Output & `no_candidate`** | Prompt format `skill_review_prompt_v1` (`<= 32 KiB` UTF-8). Model output `skill_review_output_v1` strict JSON: `no_candidate` or `candidate` (`draft`\|`patch`, max 1 revision per turn, SP3 byte/resource limits). Parse failure records `cancelled`/`discarded(parse_error)` while keeping invocation accounting. **`no_candidate` LOCKED:** records terminal `succeeded_no_candidate` **and** writes a durable success marker for `(task_id, binding)` with `result_ref=None` (explicitly distinct from `skill_review_result_lost`). | For `succeeded_no_candidate`, `result_ref=None` is valid when the `succeeded` Job exists in the snapshot and returns the prior `job_id` while blocking new windows; only a snapshot missing that `succeeded` Job (or missing the `draft`/`patch` result revision) triggers `skill_review_result_lost`. |
| **4** | **Accounting & Rollout Quota** | Scoped by `(owner_id, repo_id)` + UTC calendar day (`YYYY-MM-DD`). Durable reservation created pre-send in `policy.db` (`skill_review_invocations`, unique per `(job_id, attempt)`). Settle **every** actual invocation (including cancelled/timeout, recording `cost_usd='unknown'`, never fabricating `"0.00"`). **Rollout cap LOCKED:** `max_reviews_per_day = 20` (`DEFAULT_MAX_SKILL_REVIEWS_PER_DAY = 20`) when explicitly configured & enabled for `(owner_id, repo_id)`. | Fail closed to **`0`** (`quota_exhausted`) when unconfigured or disabled, and fail closed (`accounting_locked`) while a `skill_review_accounting_locks` row is `'locked'` after policy restore until operator reconciliation/unlock. |
| **5** | **Batch Promotion (`SP1` Action)** | SP1 approval action `ApprovalAction.SKILL_PROMOTE` (`"skill_promote"`) signs `CanonicalPromotionManifest(schema_version=1, owner_id, source_repo_id, target_scope="owner", items=[(skill_id, revision_epoch, revision, head_digest, closure_resource_digests, expected_owner_head_ref)])`. Executed in one all-or-nothing transaction guarded by `skill_promotion_grants`. | Any head/closure/lineage/policy/grant conflict aborts the entire batch with zero partial owner-scope visibility. |
| **6** | **Owner Default & Dormant Lifecycle** | Default-change proposal requires **`>= 5` valid MCP `ReadAck`s** (never `ServedReceipt`-only or local files) across **`>= 2` repos** (or **`>= 3` tasks** in single-repo), with `candidate_success_rate >= current_default_success_rate`, always owner-approved. Variant becomes **`dormant`** after **`90` idle days** (`DEFAULT_DORMANT_IDLE_DAYS = 90`) without a new qualifying `ServedReceipt`/`ReadAck`; recoverable explicitly via owner or promotion queue. | Dormant demotion **never** moves or unpins `repo_pins` (pinned repos receive `pinned_variant_dormant` warnings when included by explicit pin). |

---

## 3. Exact SP3 / SP4 Interfaces & Schema Surface

### 3.1 `brain.db` `v14` (`STORE_V14_MIGRATION`) & Restore
- **Review tables:** `skill_review_slots`, `skill_review_windows`, `skill_review_markers`, `skill_review_task_epochs`, `skill_review_restore_state`, `skill_review_pending`.
- **Shared SP4-4 tables (Phase 2 ready):** `skill_variant_merges`, `skill_dormant_states`, `skill_default_proposals`.
- **Restore (`SkillReviewRestoreStageHook`):**
  - Preserves durable `succeeded_*` and `history_unknown` markers across intermediate snapshots (`live -> A (without T) -> B (with T)`).
  - When live `brain.db` is lost (`live_db_path` missing/unreadable), records `max_live_loss_epoch` in `skill_review_restore_state` and marks pre-recovery snapshot tasks lacking a `succeeded_*` marker as `history_unknown` (while newly created post-restore tasks at higher `restore_epoch` evaluate cleanly).
  - Pre-queue restore cleanup moves any snapshot `queued`/`leased`/`running` review job for a task with a `succeeded_*` or `history_unknown` marker to `cancelled` (`restore_superseded`) without altering `policy.db` accounting.

### 3.2 `policy.db` `v11` (`POLICY_V11_MIGRATION`) & Restore
- **Review quota & lock tables:** `skill_review_quota_configs`, `skill_review_invocations`, `skill_review_accounting_locks`.
- **Promotion grants:** Widen `skill_activation_grants.grant_action` CHECK constraint to `('skill_activate', 'reject', 'skill_promote')` and add `skill_promotion_grants` + `skill_promotion_grant_items` for Phase 2 SP4-4.
- **Policy restore (`SkillReviewPolicyRestoreStageHook`, `_policy_skill_review_restore.py`):**
  - Carries forward `skill_review_invocations` (preserving `counted=1` and `cost_usd='unknown'`) and `skill_review_accounting_locks` from `live_db` so post-restore usage never drops below pre-restore committed count.
  - Locks affected `(owner_id, repo_id, utc_day)` scopes `'locked'` on divergent restore or missing live policy DB until explicit reconciliation/unlock (`accounting_locked`).

### 3.3 Unified Admission & Wire Surface
- **Single Entry Admission:** `SkillReviewService` (`src/superbrain/application/skill_review.py`, split with cohesive internal helpers `_skill_review_preflight.py`, `_skill_review_lifecycle.py`, `_skill_review_mcp.py`, hexagonal ports `ports/_skill_review_store.py`, and storage adapter `SkillReviewStoreAdapter` in `storage/skill_review.py`) serves both:
  1. Automatic post-session triggers (daemon continuity/session-close hook; requires `error_fixed` / `user_correction` material on W1 per §8.10:868)
  2. Manual `request_improvement(job_kind="skill_review")` via `HandoffKernelDomain` / `KernelBridge`
- **Daemon O9 Default Wiring (`SP4-1` vs `SP4-3`):** In Phase 1 (`_daemon_handoff_factory.py` & `daemon_entry.py`), `build_default_skill_review_service(..., profile_resolver=None)` defaults `host_receipt=None` and `current_fingerprint=None`, failing closed (`profile_unverified`, 0 spawns, emitting `skill_review_pending`) unless an explicit/test `profile_resolver` supplies a verified native receipt & live fingerprint. Production O9 host-receipt discovery & live fingerprint resolution (`profile_resolver` default) lands in **SP4-3** alongside `GuardedReviewRunner` execution.
- **MCP Wire Contract (`schemas/mcp-tools-v2.json` unchanged):**
  - `request_improvement(job_kind="improvement")` -> `CAPABILITY_UNAVAILABLE` (SP6).
  - `request_improvement(job_kind="skill_review")`:
    - Admitted / Active W1 reuse (same binding, even if source window grew per §8.10:895) / Intact `succeeded` reuse / Exact same-window terminal retry (§8.10:901) -> `RequestImprovementResult(job_id=..., state=...)`.
    - Client idempotency replay -> SP1 §6.3 cached result (or `IDEMPOTENCY_CONFLICT` on payload drift).
    - Slot/binding/window conflict on different payload -> `REVISION_CONFLICT`.
    - `result_lost` (marker present with missing `succeeded` Job or missing `draft`/`patch` result) -> internal `BrainError(ErrorCode.REVISION_CONFLICT, "skill_review_result_lost: job_id=<id>")` carrying `skill_review_result_lost` + `job_id` diagnostically while `make_error_envelope` keeps wire `ErrorEnvelope.error.message = "revision conflict"` under frozen `schemas/mcp-tools-v2.json` (and `SkillReviewService` / `prepare_task` emit `"skill_review_result_lost"` + `job_id`).
    - `blocked_history_unknown` -> internal `BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill_review_history_unknown")` (`ErrorEnvelope.error.message = "capability unavailable"`, while `SkillReviewService` / `prepare_task` emit `"skill_review_history_unknown"`).
    - Unconfigured quota (`0`), disabled flag, `quota_exhausted`, `accounting_locked`, `profile_unverified`, `no_review_material` -> `CAPABILITY_UNAVAILABLE` (carrying diagnostic `reason_code` internally).
  - `prepare_task`: emits `"skill_review_pending"` (with `SkillReviewSeam` encoding `session_ref` cleanly into `OpaqueId`), `"skill_review_result_lost"`, and `"skill_review_history_unknown"` in `degraded_codes` when applicable for the active task/checkout.
