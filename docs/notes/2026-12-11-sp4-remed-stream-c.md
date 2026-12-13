# SP4 Remediation Stream C (`F11`–`F15`) Fix Notes & Evidence

- **Branch:** `swarm-sp4-stream-c-7eab64a5` (based on `9a6a49f5`, merged v8 oracle reseal `8149d27d888a380d597fab56b0906d46ae092ec2`)
- **Oracle Seal Manifest:** `sp4-remediation-test-seal.json` (`sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, `310` files)
- **Owned Implementation Surface (`src/`):**
  - `src/superbrain/domain/skills/_promotion_thresholds.py`
  - `src/superbrain/domain/skills/promotion.py`
  - `src/superbrain/application/_approvals_actions.py`
  - `src/superbrain/application/_approvals_types.py`
  - `src/superbrain/application/_handoff_render.py`
  - `src/superbrain/application/_skill_promotion_batch.py`
  - `src/superbrain/application/_skill_promotion_defaults.py`
  - `src/superbrain/application/_skill_promotion_operator.py`
  - `src/superbrain/application/_skill_promotion_variants.py`
  - `src/superbrain/application/approvals.py`
  - `src/superbrain/application/skill_promotion.py`
  - `src/superbrain/application/skills.py`
  - `src/superbrain/composition/review_cli_entry.py`
  - `src/superbrain/storage/_skill_models.py`
  - `src/superbrain/storage/_skill_promotion_sql.py`
  - `src/superbrain/storage/_skill_queries.py`

---

## F11 — Real CLI -> Operator -> Approval `skill_promote` Lifecycle & `prepare_task` Dormant Pin Warning

### 1. Invariant
Every operator `skill_promote` proposal lifecycle action (`list`, `show`, `challenge`, `approve`, `reject`) through CLI and HTTP operator paths must bind strictly to the canonical proposal identity, digest, and risk policy without bypassing `--approval-file` or causing spurious conflicts, and every work `prepare_task` delivery referencing a pinned dormant variant must surface `pinned_variant_dormant` in `degraded_codes`.

### 2. Sibling Sweep
- **CLI Entry (`src/superbrain/composition/review_cli_entry.py`):** Checked `approve`, `reject`, `apply`, `rollback`, `list`, `show`, and added `--promotion-file <abs>` + `review challenge <id> [--action approve|reject] [--promotion-file <abs>]`; enforced `profile_path` existence first (`NOT_FOUND` rc 1) and required `--approval-file` on mutating `approve`/`reject`/`apply`/`rollback` (`INVALID_INPUT` rc 1). Verified `cli/main.py` forwards args through `run_review_cli` cleanly (`holds`).
- **Operator Service (`src/superbrain/application/approvals.py`, `_approvals_actions.py`, `_approvals_types.py`):** Checked `list_proposals`, `show_proposal`, `challenge_proposal`, `approve_proposal`, and `reject_proposal` across batch (`skill_promote.batch.*`), variant merge (`skill_promote.merge.*`), default switch (`skill_promote.default.*`), and `skill_activate.*` proposals. Allowed `/v2/operator/proposal/reject` on `skill_promote.*` using `ApprovalAction.REJECT` (`RiskLevel.HIGH`) while `SKILL_PROMOTE` challenges read `view["risk_level"]` (`LOW` for plain text, `HIGH` for high-risk batch); updated `/v2/operator/proposal/show` to accept optional `"promotion"` body; updated `SkillStore` grant commit check (`is_promotion_grant_committed_in_store` in `src/superbrain/storage/_skill_queries.py`) for `grant_action == "reject"` and `r.status != 'rejected'` on `__variant_merge__` so rejects settle cleanly without `revision_conflict`. Checked existing `review_apply` proposals (`holds`).
- **Delivery Rendering (`src/superbrain/application/_handoff_render.py`, `_skill_promotion_operator.py`, `skill_promotion.py`):** Added `dormant_pin_degraded_codes` inspecting both `read_delivered_skill_items` and `list_pins_for_repo` for non-revoked/non-quarantined `SkillStatus.DORMANT` entries and surfaced it via `SkillPromotionService.delivery_degraded_codes` inside `_render_delivery`. Checked DR-lock path in `_render_delivery` (`holds` — omits items and emits `skill_revocation_history_unknown`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | `tx_approve_variant_merge_status(..., status="rejected")` + `is_promotion_grant_committed_in_store` differentiate pending/rejected/approved merge grants and settle idempotent operator replays safely. |
| 2 | Restore, rollback and migration rewind state | `holds` | Operator `skill_promote` continues verifying `trust_generation` and `restore_epoch` inside `verify_restore_epoch_parity` and `PolicyStore` nonce consumption before store writes. |
| 3 | Old binaries, old data, version fences | `holds` | No schema or wire payload version break; existing single-action `skill_promote` envelopes and `SkillApprovalFile` JSON remain readable (`--promotion-file` is additive). |
| 4 | Every path to the same invariant | `fixed here` | Wired `list`, `show`, `challenge`, `approve`, and `reject` across CLI (`review_cli_entry.py`), operator HTTP routes (`operator_entry.py` / `approvals.py`), and `prepare_task` (`_handoff_render.py`). |
| 5 | Concurrency, shutdown and cutoffs | `holds` | CLI commands and operator handlers execute under existing synchronous request scope / transaction locking with single-use nonce CAS guards. |
| 6 | Authority, identity and scope | `fixed here` | Mutating CLI `approve`/`reject`/`apply`/`rollback` fail closed without `--approval-file`; `SKILL_PROMOTE` challenges bind `subject_id = manifest_digest` and server `risk_level` rather than trusting client flags. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Unknown `skill_activate.*` targets (`rev is None`) raise `ErrorCode.NOT_FOUND`; invalid `--action` or missing `--approval-file` exits with `ErrorCode.INVALID_INPUT`. |
| 8 | What actually left, and to whom | `holds` | `degraded_codes` exposes only static `pinned_variant_dormant` enum code; `dormant_pin_degraded_codes` filters `owner_id == owner_id` and suppresses revoked/quarantined items. |
| 9 | The world outside the daemon | `holds` | CLI reads `--promotion-file` / `--approval-file` strictly at invocation boundary and passes canonical payload to the authenticated server for verification against store state. |
| 10 | Evidence and oracles | `fixed here` | Verified end-to-end by `test_f11` (`test_sp4_remed_c_promotion.py`), `test_review_apply_cli_and_operator.py`, `test_i3_2_operator_cli_regressions.py`, and killed behavioral mutant `M1_F11_skip_dormant_warning` (`rc=1`). |
| 11 | The document agrees with itself | `holds` | All symbol names, CLI flags (`--promotion-file`, `--approval-file`), and behavior in this note match the final committed diff. |

---

## F12 — Script-Bearing Variant Merges Gated by `ApprovalAction.SKILL_ACTIVATE`

### 1. Invariant
A validly proposed script-bearing, executable, or command-reference variant merge must commit cleanly under `ApprovalAction.SKILL_PROMOTE` into non-selectable `SkillStatus.PENDING_APPROVAL` and remain unselectable and unreadable until an explicit owner `ApprovalAction.SKILL_ACTIVATE` approval pins the exact `(skill_id, revision_epoch, revision, digest)` and full closure resource digests, while pure-markdown merges activate directly without `SKILL_ACTIVATE`.

### 2. Sibling Sweep
- **Merge Proposal & Approval (`src/superbrain/application/_skill_promotion_variants.py`):** Tagged legitimate scripted/command-reference merges at `propose_variant_merge_op` via `_assess_merged_scripted` and `"proposed_scripted"` inside `_resources_to_json`; in `approve_variant_merge_op`, routed legitimate scripted merges to `SkillStatus.PENDING_APPROVAL` (preserving `check_scripted_risk_agreement` refusal `unactivated_scripted_resource` whenever merged output is tampered to scripted after proposal without `proposed_scripted=True`, and keeping pure-markdown merges directly `SkillStatus.ACTIVE`). Checked `propose_variant_merge_op`, `approve_variant_merge_op`, `reject_variant_merge_op`, and `resources_from_json`.
- **Activation & Operator Resolution (`src/superbrain/application/skills.py`, `approvals.py`, `_approvals_actions.py`, `_skills_activate.py`):** Updated `SkillService.find_proposal_revision` to resolve canonical 2-part `skill_activate.<skill_id>` unambiguously from pending revisions in `owner_id` (falling back to `list_revisions_by_skill_id` when none are pending; raising `REVISION_CONFLICT` if ambiguous and `NOT_FOUND` when absent); `_prepare_proposal_action` looks up short 2-part aliases via the immutable signed `message.subject_id` (after cross-owner `find_proposal_revision` hiding checks); verified `activate_skill_revision` requires `ApprovalAction.SKILL_ACTIVATE` pinning full `SkillRef` + `closure_resource_digests`.
- **Selection, Read & Pin (`src/superbrain/storage/_skill_queries.py`, `domain/skills/eligibility.py`, `application/_skills_delivery.py`):** Verified `PENDING_APPROVAL` revisions never satisfy `is_served_by_selection` or `is_explicit_read_allowed` and are rejected by `prepare_skill_get_artifact`, `search_skills_readonly`, `pin_family`, and `read_head_row_in_tx` (`SkillStatus.ACTIVE` required). Checked batch promotion path (`_skill_promotion_batch.py`) which already lands scripted batch promotions into `PENDING_APPROVAL` (`holds`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | `tx_approve_variant_merge_status` and `tx_create_revision` execute together in the store transaction, and `is_promotion_grant_committed_in_store` verifies `(skill_id, revision_epoch, revision, digest)` on `PENDING_APPROVAL`/post-merge owner revisions (`grant.restore_epoch`, `revision=1`) regardless of subsequent `SKILL_ACTIVATE` status changes. |
| 2 | Restore, rollback and migration rewind state | `holds` | `PENDING_APPROVAL` merged revisions retain `SkillRef` (`revision_epoch`, `revision`, `digest`) and require fresh `trust_generation` + `restore_epoch`-checked `SKILL_ACTIVATE` nonces after restore. |
| 3 | Old binaries, old data, version fences | `holds` | `resources_from_json` accepts both legacy JSON entries without `"proposed_scripted"` (`_proposed_scripted_flag` returns `None`) and new tagged entries with zero schema change. |
| 4 | Every path to the same invariant | `fixed here` | Checked pure-markdown merge (`ACTIVE`), scripted merge (`PENDING_APPROVAL` -> `SKILL_ACTIVATE`), post-proposal tampering (`unactivated_scripted_resource` preserved), reject (`REJECTED`), and operator `skill_activate.<id>` show/challenge/approve. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | `approve_variant_merge_op` and `reject_variant_merge_op` use CAS `WHERE status = 'pending_review'` guards and merge grants under single-writer transaction discipline. |
| 6 | Authority, identity and scope | `fixed here` | Server computes `_assess_merged_scripted(norm_res)` independently from bytes and flags (`_proposed_scripted_flag`), preventing `SKILL_PROMOTE` from directly activating scripted code without `SKILL_ACTIVATE` pinning the full digest + resource closure. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Missing/ambiguous `skill_activate.<skill_id>` or missing `proposed_scripted` after tampering fails closed (`NOT_FOUND` / `unactivated_scripted_resource`). |
| 8 | What actually left, and to whom | `holds` | `PENDING_APPROVAL` scripted merges cannot enter `prepare_task`, `search_knowledge`, `get_artifact`, or `pin_family` until activated. |
| 9 | The world outside the daemon | `holds` | Merged bytes and digests reside content-addressed in CAS and SQLite; operator SSH signatures bind exact proposal and closure digests. |
| 10 | Evidence and oracles | `fixed here` | Verified by `test_f12` (`test_sp4_remed_c_promotion.py`), `test_sp4_skill_promotion.py` (including post-proposal tampering cases), and killed behavioral mutant `M2_F12_ignore_proposed_scripted` (`rc=1`). |
| 11 | The document agrees with itself | `holds` | Consistent with SP4 §8.6 & §20 case 81 and exact behavior in `_skill_promotion_variants.py` and `skills.py`. |

---

## F13 — Stable Owner/Family Default Across Head Updates, Dormancy & Restore

### 1. Invariant
An owner family's initial default variant must remain stably pinned across revision/head updates, variant additions, dormant sweeps, and dormancy/policy restores—switching unpinned default only upon an owner-approved default switch with locked threshold evidence, while leaving existing repo pins untouched.

### 2. Sibling Sweep
- **Storage Default Query (`src/superbrain/storage/_skill_models.py`):** Fixed `read_owner_default_variant_sql` so unswitched owner-default fallback (`skill_default_proposals` has no `'approved'` row) orders owner heads strictly by creation insertion order `h.rowid ASC, h.variant_key ASC` (removing both `h.updated_at ASC` and `CASE WHEN h.variant_key = 'default' THEN 0 ELSE 1 END`), while accepting `(h.active_skill_id IS NOT NULL OR r.status IN ('active', 'dormant'))` (and `r.digest = h.head_digest`) so initial dormant/cleared heads never flip default to later variants or literal `'default'` insertions without an approved switch.
- **Restore & Dormancy Paths (`src/superbrain/storage/_skill_ops.py`, `_skill_queries.py`, `application/_skill_promotion_dormant.py`, `_skill_promotion_defaults.py`):** Checked `transition_variant_dormancy_in_tx` (`_skill_ops.py`) preserves `h.rowid` when updating `active_skill_id`/`updated_at` on `skill_heads`; verified `apply_default_switch_op` writes an `'approved'` `skill_default_proposals` record without touching `skill_pins` for any repository. Checked `read_dormant_and_defaults_maps` (`_skill_models.py`) and `select_local` fallback ordering (`holds`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | Policy grant consumption (`policy.consume_approval_and_open_skill_promotion_grant` in `policy.db`) and store upsert (`tx_upsert_default_proposal` in `brain.db`) are two separate durable steps joined by crash recovery via `reconcile_pending_promotions_op` and `is_promotion_grant_committed_in_store`. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | Preserving insertion order via `h.rowid ASC` + `(h.active_skill_id IS NOT NULL OR r.status IN ('active', 'dormant'))` keeps initial default invariant across head updates, dormancy sweep/restore cycles, active-pointer clears, and policy backup/restore reopens. |
| 3 | Old binaries, old data, version fences | `holds` | Query uses existing `skill_heads`, `skill_revisions`, and `skill_default_proposals` columns with zero schema migration. |
| 4 | Every path to the same invariant | `fixed here` | Checked `read_owner_default_variant`, candidate evaluation in `_skill_models.py`, `evaluate_default_switch`, `apply_default_switch`, `sweep_dormant_variants`, and `restore_dormant_variant`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | All head and default-proposal updates serialize through SQLite write transactions and CAS status guards. |
| 6 | Authority, identity and scope | `holds` | Only an owner-signed `DefaultSwitchProposal` passing locked `DefaultThresholdConfig` evidence alters `owner_default`, and `skill_pins` remain repo-scoped and untouched. |
| 7 | Fail closed at limits and on the unknown | `holds` | Candidate variants without met `DefaultThresholdConfig` ReadAck/distinct-repo thresholds or without matching `head_digest` fail closed. |
| 8 | What actually left, and to whom | `holds` | Repo X pinned to `ref_a1` continues receiving `ref_a1` while unpinned Repo Y resolves the active owner default (`var-a` until approved switch, `var-b` afterward). |
| 9 | The world outside the daemon | `not applicable` | Default selection and repo pins are evaluated strictly from daemon-managed SQLite and policy databases with no external workspace filesystem dependency. |
| 10 | Evidence and oracles | `fixed here` | Verified by `test_f13` (`test_sp4_remed_c_promotion.py`), `test_sp4_skill_promotion.py` default-switch suites, and killed behavioral mutant `M3_F13_order_by_updated_at` (`rc=1`). |
| 11 | The document agrees with itself | `holds` | Matches `read_owner_default_variant_sql` in `_skill_models.py` verbatim. |

---

## F14 — `get_artifact` Pinned Dormant Delivery Read & Single Usage Result Under Retries

### 1. Invariant
A delivery-mode `get_artifact` request for a repo-pinned, non-revoked, non-quarantined dormant skill variant must serve the artifact cleanly (preserving idempotent retry semantics and issuing a fresh `served_receipt_id` per send attempt) while inserting at most one `skill_get_results` row for that `result_id`, and unpinned/revoked/quarantined dormant targets must remain denied.

### 2. Sibling Sweep
- **Delivery Preparation & Commit (`src/superbrain/application/skill_promotion.py`, `_skill_promotion_operator.py`):** Fixed `SkillPromotionService.prepare_get_artifact` so pinned dormant delivery requests return `(blobs, _apply_pinned_dormant)` which invokes `apply_pinned_dormant_get_artifact` (`tx_record_skill_get_result`) directly ONCE instead of calling `base_apply(tx)` beforehand (which caused `sqlite3.IntegrityError: UNIQUE constraint failed: skill_get_results.result_id` on first attempt). Verified idempotent replay under identical `idempotency_key` reuses the committed `result_id` via `KernelDispatcher`, renders via `render_pinned_dormant_artifact_ok`, and issues a distinct `served_receipt_id` send attempt.
- **Denial Controls (`src/superbrain/application/_skills_delivery.py`, `_skill_promotion_operator.py`):** Checked `is_pinned_dormant_eligible` and `render_pinned_dormant_artifact_ok`: both enforce `owner_id`, repo pin match, DR-lock (`is_skill_serving_blocked_by_dr_lock`), and `!(_rev_revoked or _rev_quarantined)` (including resource/closure/lineage blocks). Unpinned `ws_y` delivery `get_artifact` fails closed with `ErrorCode.NOT_FOUND` (while SP3/SP4 historical `read_mode="explicit"` remains governed by `is_explicit_read_allowed` in `domain/skills/eligibility.py`). Revoked/quarantined pinned dormant variants return `status="redacted"` with `resources=[]`.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | Eliminated duplicate `skill_get_results` insert in `_apply_pinned_dormant`; idempotent `result_id` and `send_attempts` preserve clean crash-retry semantics. |
| 2 | Restore, rollback and migration rewind state | `holds` | `render_pinned_dormant_artifact_ok` checks `is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch())` and live revocation/quarantine on every render and replay. |
| 3 | Old binaries, old data, version fences | `holds` | Uses existing `skill_get_results` schema (`ON CONFLICT` not silently masked; single clean write). |
| 4 | Every path to the same invariant | `fixed here` | Checked initial `prepare_task` nomination (`record_work_delivery_with_dormant_pins`), delivery `get_artifact`, idempotent retry `get_artifact`, unpinned delivery denial, and revoked/quarantined redaction (`L0`/`L1`/`L2`). |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Executes inside `KernelDispatcher` idempotency reservation and single SQLite write transaction. |
| 6 | Authority, identity and scope | `holds` | Checks `rec.principal_id == principal.principal_id`, `rec.owner_id`, repo `pin`, `read_mode == "delivery"`, and live policy revocations/quarantines before returning bytes. |
| 7 | Fail closed at limits and on the unknown | `holds` | Revoked, quarantined, restricted-lineage, missing-pin, DR-locked, or wrong-principal reads fail closed (`NOT_FOUND`, `CAPABILITY_UNAVAILABLE`, or `redacted`). |
| 8 | What actually left, and to whom | `holds` | Only non-revoked/non-quarantined repo-pinned deliveries leave bytes, each recorded with a `ServedReceipt` attempt; redacted reads emit `resources=[]` with zero CAS reads. |
| 9 | The world outside the daemon | `holds` | Content comes strictly from digest-verified CAS closure blobs; revoked/quarantined state in `policy.db` overrides cached `skill_get_results` `"ok"` status on render/retry. |
| 10 | Evidence and oracles | `fixed here` | Verified by `test_f14` (`test_sp4_remed_c_promotion.py`, `cnt == 1` across `g1`+`g2`, distinct `served_receipt_id`, unpinned `ws_y` denial, revoked denial) and killed mutant `M4_F14_double_insert_result` (`rc=1`). |
| 11 | The document agrees with itself | `holds` | Matches `prepare_get_artifact`, `apply_pinned_dormant_get_artifact`, and `render_pinned_dormant_artifact_ok`. |

---

## F15 — Validated POSIX Relative Resource Closure Paths Across Batch, Merge & Default

### 1. Invariant
Every skill promotion closure resource name across batch manifest parsing, resource construction, closure digest computation, variant merging, and default switching must accept valid nested normalized POSIX relative paths (and `"SKILL.md"`) and atomically reject path traversal, absolute/Windows-backslash paths, symlinks, duplicates, or invalid relpaths with `ErrorCode.INVALID_INPUT` before mutating signed digests or store state.

### 2. Sibling Sweep
- **Domain Validator & Closure Builder (`src/superbrain/domain/skills/promotion.py`):** Added `validate_promotion_resource_name(name)` wrapping SP3 `validate_resource_relpath(name)` (allowing `"SKILL.md"`, converting `BrainError` into `ErrorCode.INVALID_INPUT` `"invalid resource name"`), enforced it in `PromotionSkillResource.__post_init__` and `compute_skill_closure_digests` (rejecting invalid or duplicate names), and exported `validate_promotion_resource_name`.
- **Batch Manifest & Operator Payload Parsers (`src/superbrain/application/_skill_promotion_batch.py`, `_skill_promotion_operator.py`):** Updated `_check_manifest_binding` (`_skill_promotion_batch.py`) to validate every `item.closure_resource_digests` entry name via `validate_promotion_resource_name` and reject duplicates before opening grants; updated `_parse_resource_digests` (`_skill_promotion_operator.py`) to validate resource names via `validate_promotion_resource_name` and enforce non-empty `str` digests across operator/merge/default payloads.
- **Variant Merge & Storage (`src/superbrain/application/_skill_promotion_variants.py`, `domain/skills/relpath.py`):** Checked `resources_from_json` and `propose_variant_merge_op` (both construct `PromotionSkillResource` / `compute_skill_closure_digests`, which automatically invoke `validate_promotion_resource_name`) and SP3 submission path (`holds`, already uses `validate_resource_relpath`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | Relpath validation runs purely in memory prior to opening any store transaction or promotion grant, leaving store and digests untouched on error. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure path-syntax & closure validation before store writes touches no persistent store or epoch counter. |
| 3 | Old binaries, old data, version fences | `holds` | Canonical digest ordering (`sorted` by normalized POSIX name) preserves all existing flat-filename and nested-POSIX closures identically. |
| 4 | Every path to the same invariant | `fixed here` | Validated across `PromotionSkillResource`, `compute_skill_closure_digests`, batch `_check_manifest_binding`, operator `_parse_resource_digests`, and variant merge `resources_from_json` / `propose_variant_merge_op`. |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Stateless pure string/tuple validation without locks or I/O waits. |
| 6 | Authority, identity and scope | `holds` | Name validation runs before nonce consumption and approval signature verification so malformed paths never consume nonces or corrupt signed manifest digests. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Empty names, leading `/`, `..`, backslashes `\`, over-limit paths, non-strings, and duplicate resource names raise `ErrorCode.INVALID_INPUT` immediately. |
| 8 | What actually left, and to whom | `holds` | Error messages emit static `"invalid resource name"` without echoing attacker-controlled path strings into logs or exceptions. |
| 9 | The world outside the daemon | `holds` | Ensures all closure resource names stay strict virtual POSIX relpaths inside CAS metadata with no host path separator leakage (`\` or drive/UNC/traversal prefixes). |
| 10 | Evidence and oracles | `fixed here` | Verified by `test_f15` (`test_sp4_remed_c_promotion.py` — nested `"refs/guides/checklist.md"` across batch/merge/default plus traversal/backslash/abs/empty rejection preserving signed digests) and killed mutant `M5_F15_bypass_relpath_validation` (`rc=1`). |
| 11 | The document agrees with itself | `holds` | Matches `validate_promotion_resource_name`, `_check_manifest_binding`, and `_parse_resource_digests`. |

---

## Stage-2 `#664` Remediations Addendum (3-Part 11-Lens Note)

### 1. Invariants Closed (`#664` Items 1–5)
- **Batch/Default Reject Durability (`F11/F13`):** Signed promotion rejections must verify full proposal closure digests and record a durable terminal outcome governing retries, challenges, grant reconciliation, and competing approvals.
- **Short Alias Subject Binding (`F11`):** An accepted proposal alias must bind deterministically to the same immutable `(skill_id, revision_epoch, revision)` subject across commit, retry, and newly pending revisions without weakening cross-owner `NOT_FOUND` hiding.
- **Merge Grant Epoch/Status Identity (`F12`):** Merge grant reconciliation must join on exact `(skill_id, revision_epoch, revision, digest)` and preserve committed merge history across subsequent `SKILL_ACTIVATE` approvals or rejections.
- **Inferred Owner Default Preservation (`F13`):** Unswitched owner default selection must retain its initial `skill_heads.rowid` variant across dormancy (`active_skill_id IS NULL`), head updates, and later literal `'default'` additions until an approved default switch.
- **Unique Resource Closure Names (`F15`):** Every operator/manifest payload resource list must reject duplicate resource names under the same closure uniqueness rule as domain digest construction.

### 2. Sibling Sweep (`#664`)
- Checked `reject_batch_promotion_op` (`_skill_promotion_batch.py`), `reject_default_switch_op` (`_skill_promotion_defaults.py`), `reject_variant_merge_op` (`_skill_promotion_variants.py`), `_commit_operator_reject` + `prepare_promotion_view_op` (`_skill_promotion_operator.py`), `is_promotion_grant_committed_in_store` + `tx_record_batch_promotion_rejection` + `tx_upsert_default_proposal` (`_skill_queries.py`), `apply_default_switch_op` / `_validate_batch_preconditions`, `OperatorService._prepare_proposal_action` (`_approvals_actions.py`) + `SkillService.find_proposal_revision` (`skills.py`), `read_owner_default_variant_sql` (`_skill_models.py`), and `_parse_resource_digests` (`_skill_promotion_operator.py`) — all paths aligned cleanly (`holds` / `fixed here`).

### 3. Lens Table (`#664`)

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | Batch rejections record both `skill_promote_reject:<owner>:<digest>` and `skill_promote_reject_grant:<owner>:<digest>:<approval_id>` in `applied_intents` inside `store.transaction()`; default rejections persist `status='rejected'` in `skill_default_proposals`; `is_promotion_grant_committed_in_store` reconciles open reject grants cleanly and joins `__variant_merge__` on `(revision_epoch, revision=1)`. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | Merge reconciliation tolerates post-merge `SKILL_ACTIVATE` `REJECTED` transitions while still pinning exact `grant.restore_epoch`; `read_owner_default_variant_sql` survives dormancy/active-pointer clearing (`r.status IN ('active', 'dormant')`) and policy restore reopens. |
| 3 | Old binaries, old data, version fences | `holds` | Uses existing `applied_intents`, `skill_default_proposals`, and `skill_heads` tables with zero schema version bump. |
| 4 | Every path to the same invariant | `fixed here` | Closed batch/default rejection across challenge, CLI, operator approve/reject, and grant reconciliation; aligned `_parse_resource_digests` duplicate check with `_check_manifest_binding` and `compute_skill_closure_digests`; bound short `skill_activate.<id>` retries across commit, replay, and newer revisions. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | `tx_record_batch_promotion_rejection` and `tx_upsert_default_proposal` enforce atomic single-writer SQLite uniqueness/terminal-state checks inside `store.transaction()`. |
| 6 | Authority, identity and scope | `fixed here` | Cross-owner calls on both canonical and short `skill_activate.*` IDs call `find_proposal_revision` BEFORE `_parse_approval`, preserving anti-oracle `NOT_FOUND`; batch and default reject handlers verify full signed closure `resource_digests`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Duplicate resource names in `_parse_resource_digests`, mismatched closure digests on reject, terminal rejected batch/default re-challenges, and equal-digest merge siblings in mismatched epochs all fail closed. |
| 8 | What actually left, and to whom | `holds` | `NOT_FOUND` runs before `_parse_approval` so cross-owner callers learn nothing from `IDENTITY_MISMATCH` probes. |
| 9 | The world outside the daemon | `not applicable` | All `#664` guards validate signed wire payloads, closure digests, and SQLite/policy state without touching host filesystem paths outside CAS/stores. |
| 10 | Evidence and oracles | `fixed here` | Verified by `VERIFY_664_EDGES_OK`, `test_sp3_skill_submission.py` (including cross-owner `NOT_FOUND` test), `test_sp4_remed_c_promotion.py`, dual-Python runs under v8, and 7/7 killed mutants (`M1`–`M5` + `M6_664_F13_dormant_drops_default` + `M7_664_F15_allow_dup_operator_digest`). |
| 11 | The document agrees with itself | `fixed here` | Corrected `tx_create_revision`, `find_proposal_revision` raise/return behavior, `read_owner_default_variant_sql` ordering, and v8 verification receipts below. |

---

## Stage-2 `#681` Remediations Addendum (3-Part 11-Lens Note)

### 1. Invariants Closed (`#681` Items 1–5)
- **Batch Terminal Decision Mutual Exclusion (`#681-1`):** A batch promotion manifest `(owner_id, manifest_digest)` may commit at most one terminal decision (`approved` or `rejected`), enforced atomically inside `store.transaction()` alongside its store mutation and reflected consistently in `prepare_promotion_view_op`.
- **Owner-Scoped Default Proposals & Rejection Non-Reservation (`#681-2`):** Every lookup, upsert, and rejection of a default-switch proposal is isolated by `owner_id` (validating candidate ownership on `reject` and recording durable rejections in `applied_intents` without reserving a fresh global `skill_default_proposals.proposal_id`), so no owner can hijack or collide with another owner's `proposal_id`.
- **Server-Controlled Internal Grant Markers (`#681-3`):** Caller-supplied batch `source_repo_id` cannot start with internal sentinel prefix `__`, and batch rejection opens grants under server-controlled `source_repo_id="__batch_reject__"` with explicit action-and-sentinel dispatch in `is_promotion_grant_committed_sql`.
- **Batch & Default Challenge Risk Parity (`#681-4`):** `prepare_promotion_view_op` classifies `SKILL_PROMOTE` risk for `skill_promote.batch.*` and `skill_promote.default.*` from the live candidate revisions/resources (`RiskLevel.LOW` for plain C6, `RiskLevel.HIGH` when scripted/`high_risk`/`executable`/indirect command), matching approval-verification gates while keeping `ApprovalAction.REJECT` at `RiskLevel.HIGH`.
- **Note Accuracy (`#681-5`):** Documented explicitly in `F13` Lens 1 that default-switch policy grant opening (`policy.db`) and store upsert (`brain.db`) are two separate durable steps joined by `reconcile_pending_promotions_op` rather than one cross-store transaction.

### 2. Sibling Sweep (`#681`)
- **Storage SQL & Store Queries (`src/superbrain/storage/_skill_promotion_sql.py`, `_skill_queries.py`):** Checked `read_batch_decision_in_db`, `claim_batch_decision_sql`, `read_default_prop_in_db`, `upsert_default_proposal_sql`, `record_default_rejection_sql`, `is_default_proposal_rejected`, and `is_promotion_grant_committed_sql`; verified `_policy_skill_promotion.list_committed_promoted_skill_refs` already filters `grant_action = 'skill_promote'` and excludes `__*` markers (`holds`).
- **Batch, Defaults, Variants & Service Ports (`src/superbrain/application/_skill_promotion_batch.py`, `_skill_promotion_defaults.py`, `_skill_promotion_variants.py`, `skill_promotion.py`):** Updated `SkillBatchStorePort`, `VariantStorePort`, `PromotionFullStorePort`, `_validate_batch_preconditions`, `commit_batch_promotion_op`, `reject_batch_promotion_op`, `evaluate_default_switch_op`, `apply_default_switch_op`, and `reject_default_switch_op` so all entry points check `(owner_id, proposal_id)` / batch decision markers and reject `__*` repo IDs cleanly.
- **Operator Views & Challenge Prep (`src/superbrain/application/_skill_promotion_operator.py`, `_approvals_types.py`):** Updated `manifest_from_payload` to reject `source_repo_id.startswith("__")`; added `_promotion_risk_resources` in `_skill_promotion_operator.py` returning `(RiskResource("c6", executable=True),)` iff live revision/content has `high_risk`, `executable`, or `assess_promotion_risk` hits else `(RiskResource("c6"),)`; checked `_approvals_types.prepare_skill_promotion_challenge` uses `view["risk_level"]` on `SKILL_PROMOTE` and overrides to `RiskLevel.HIGH` on `REJECT` (`holds`).

### 3. Lens Table (`#681`)

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | `tx_claim_batch_promotion_decision` executes inside the same `store.transaction()` as `tx_promote_batch_to_owner` (or batch rejection); `record_default_rejection_sql` writes `skill_promote_default_reject` + `skill_promote_default_reject_grant` into `applied_intents`; `reject_batch_promotion_op` passes `source_repo_id="__batch_reject__"` so `is_promotion_grant_committed_sql` settles open reject grants cleanly on crash recovery. |
| 2 | Restore, rollback and migration rewind state | `holds` | Uses existing `applied_intents` and `skill_default_proposals` tables (scoped via reserved length-prefixed `__owner__:<len>:<owner_id>:<proposal_id>` PK when bare `proposal_id` is held by another owner) with zero schema bump and full backward compatibility. |
| 3 | Old binaries, old data, version fences | `holds` | `read_default_proposal(proposal_id, *, owner_id=None)` preserves 1-arg compatibility while scoping all operator/application callers; legacy `skill_default_proposals` `status='rejected'` rows continue matching in `is_default_proposal_rejected` and `is_promotion_grant_committed_sql`. |
| 4 | Every path to the same invariant | `fixed here` | Closed `approve -> reject`, `reject -> approve`, and concurrent double-commit across `OperatorService` challenge/commit, direct `commit_batch_promotion_op`/`reject_batch_promotion_op`, and `claim_batch_decision_sql`; enforced `owner_id` scoping across `evaluate_default_switch_op`, `apply_default_switch_op`, `reject_default_switch_op`, `prepare_promotion_view_op`, and `upsert_default_proposal_sql`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `claim_batch_decision_sql` checks `(dkey, app_key, rej_key)` and inserts `skill_promote_decision:<owner>:<digest>` without `ON CONFLICT DO NOTHING` inside SQLite write transactions, guaranteeing single-winner exclusivity under concurrent approve/reject races. |
| 6 | Authority, identity and scope | `fixed here` | `reject_default_switch_op` validates `candidate_ref` exists in `SkillScope.OWNER` for `(owner_id, group_id, candidate_variant)`; `manifest_from_payload` / batch ops block caller-supplied `source_repo_id` starting with `__`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Terminal batch/default decisions refuse subsequent challenges/commits (`REVISION_CONFLICT`); unknown `source_repo_id` on `grant_action == "reject"` returns `False` in `is_promotion_grant_committed_sql`; invalid batch decisions raise `INVALID_INPUT`. |
| 8 | What actually left, and to whom | `holds` | Owner-scoped default reads prevent one owner from seeing or colliding with another owner's `proposal_id`; `candidate_ref` ownership check prevents cross-owner default probes. |
| 9 | The world outside the daemon | `not applicable` | All `#681` checks operate strictly on signed wire manifests/proposals, policy grants, and daemon SQLite stores. |
| 10 | Evidence and oracles | `fixed here` | Verified by `VERIFY_664_EDGES_OK`, `VERIFY_681_EDGES_OK` (covering all 4 `#681` invariants + live `__batch_reject__` crash recovery), dual-Python `600 passed, 1 skipped` matrices under v8 seal, and `11/11` killed behavioral mutants (`M1`–`M11`, `rc=1`, control `rc=0`). |
| 11 | The document agrees with itself | `fixed here` | Fixed `F13` Lens 1 statement (`#681-5`), updated header/surface list (`v8` manifest, `_skill_promotion_defaults.py`, `_skill_promotion_sql.py`), and refreshed v8 verification receipts below. |

---

## Stage-2 `#687` Remediations Addendum (3-Part 11-Lens Note)

### 1. Invariants Closed (`#687` Items 1–3)
- **Injective Owner-Scoped Default Proposal Namespace (`#687-1`):** Two distinct logical `(owner_id, proposal_id)` pairs must map to disjoint storage identities that cannot collide with each other or with any caller-supplied literal `proposal_id` (`__owner__:<len>:<owner_id>:<proposal_id>`, rejecting caller `proposal_id` starting with `"__owner__:"`).
- **Exact Digest Decision Visibility (`#687-2`):** A challenge view must report the terminal decision for the exact proposal digest being presented without allowing a different digest's `pending_review` (or other) row under the same `proposal_id` to mask a durable rejection marker.
- **Fail-Closed Risk Classification on Unavailable Evidence (`#687-3`):** A `RiskLevel.LOW` promotion challenge requires verified revision metadata and readable content for every referenced skill and declared resource; missing revisions, content read errors, or missing declared resource blobs fail closed conservatively as `RiskLevel.HIGH`.

### 2. Sibling Sweep (`#687`)
- **Domain, SQL & Default Ops (`src/superbrain/domain/skills/_promotion_thresholds.py`, `storage/_skill_promotion_sql.py`, `application/_skill_promotion_defaults.py`):** Added `DefaultSwitchProposal.__post_init__` + `evaluate_default_switch_op` + `upsert_default_proposal_sql` + `record_default_rejection_sql` guards rejecting empty or `"__owner__:"`-prefixed `proposal_id`s (`ErrorCode.INVALID_INPUT`); updated `_owner_scoped_pid`, `read_default_prop_in_db`, and `upsert_default_proposal_sql` to check `_owner_scoped_pid(owner_id, proposal_id)` before bare `proposal_id` fallback while skipping `"__owner__:"`-prefixed lookups. Verified `read_default_proposal(pid)` 1-arg backward compatibility on bare legacy rows (`holds`).
- **Operator View & Risk Classification (`src/superbrain/application/_skill_promotion_operator.py`):** Updated `prepare_promotion_view_op` for `skill_promote.default.` to check `skills.is_default_proposal_rejected(owner_id=owner_id, proposal_digest=expected_dig)` BEFORE `skills.read_default_proposal`, and apply `existing_def.status` only when `existing_def.proposal_digest == expected_dig`. Checked sibling `skill_promote.batch.` (`read_batch_promotion_decision` keys strictly on `(owner_id, manifest_digest)`) and `skill_promote.merge.` (`proposal_digest` bound to unique `skill_variant_merges.proposal_id`) (`holds`). Updated `_promotion_risk_resources` to fail closed (`(RiskResource("c6", executable=True),)`) on `rev is None`, `read_revision_content` `BrainError`, or any `m.relpath not in res_bytes`.

### 3. Lens Table (`#687`)

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | `_owner_scoped_pid` lookup checks scoped PK first, preventing crash/retry from misrouting an already-scoped owner row to bare fallback; `record_default_rejection_sql` updates `skill_default_proposals` only when `existing.proposal_digest == rec.proposal_digest`. |
| 2 | Restore, rollback and migration rewind state | `holds` | Bare legacy rows continue resolving cleanly via `(proposal_id, owner_id)` and 1-arg `read_default_proposal(pid)`; newly colliding owners receive disjoint `__owner__:<len>:<owner_id>:<proposal_id>` keys with zero schema bump. |
| 3 | Old binaries, old data, version fences | `holds` | Length-prefixed encoding handles arbitrary characters (including `:`) in `owner_id` without ambiguity while maintaining full compatibility with existing rows. |
| 4 | Every path to the same invariant | `fixed here` | Enforced `"__owner__:"` reservation at `DefaultSwitchProposal.__post_init__`, `evaluate_default_switch_op`, `upsert_default_proposal_sql`, `record_default_rejection_sql`, and `read_default_prop_in_db`; closed rejection-masking on `prepare_promotion_view_op` + `record_default_rejection_sql`; closed `LOW` fallthrough in `_promotion_risk_resources` across missing revision, CAS read error, and missing declared resource blob. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Atomic SQLite transactions serialize `_owner_scoped_pid` upsert checks and marker updates cleanly. |
| 6 | Authority, identity and scope | `fixed here` | No owner can reserve `"A::p"`, `"__owner__:..."`, or share a primary key with another owner; missing/unreadable resources never downgrade to `RiskLevel.LOW`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Caller `"__owner__:"` `proposal_id` raises `INVALID_INPUT` (and `read_default_prop_in_db` returns `None`); unreadable/missing revisions or resources classify conservatively as `RiskLevel.HIGH`. |
| 8 | What actually left, and to whom | `holds` | `prepare_promotion_view_op` reveals status only for matching `(owner_id, proposal_digest)` and never exposes a `LOW` challenge without verified closure evidence. |
| 9 | The world outside the daemon | `not applicable` | All `#687` guards validate domain proposals, SQL keys, and CAS revision/resource reads inside daemon boundaries. |
| 10 | Evidence and oracles | `fixed here` | Verified by `VERIFY_664_EDGES_OK`, `VERIFY_681_EDGES_OK` (covering `#687-1` `A::p` & `p` isolation + `__owner__:` rejection, `#687-2` `D1` marker vs `D2` `pending_review`, `#687-3` missing rev + quarantined CAS + dropped declared resource -> `high`), dual-Python `623 passed, 1 skipped` matrices under v8 seal, and `14/14` killed behavioral mutants (`M1`–`M14`, `rc=1`, controls `rc=0`). |
| 11 | The document agrees with itself | `fixed here` | Updated `#681` Lens 2 reference to `_owner_scoped_pid`, added `_promotion_thresholds.py` to Owned Implementation Surface, and refreshed Round-4 v8 verification receipts below. |

---

## Stage-2 `#691` Remediations Addendum (3-Part 11-Lens Note)

### 1. Invariants Closed (`#691` Items 1–2 + Fix Note Clarification)
- **Fail-Closed Non-Blank `proposal_id` Validation (`#691-1`):** Every default-switch evaluation, construction, persistence, and lookup entry point must fail closed on explicit empty or whitespace-only `proposal_id` (`INVALID_INPUT` on evaluation/mutation; `None` on DB lookup). (`__owner__:<len>:<owner_id>:<proposal_id>` is the sole owner-scoped primary-key encoding; `A::p` was never shipped in `5187987`.)
- **Exact Digest Scoping on Conflict Guards (`#691-2`):** Rejection conflict guards and `skill_default_proposals` row updates must scope strictly to the exact `(owner_id, proposal_digest)` being acted upon so a terminal row for digest `D2` under the same `proposal_id` does not falsely block marker-only rejection of digest `D1`.

### 2. Sibling Sweep (`#691`)
- **Non-Blank `proposal_id` & Reserved Prefix (`src/superbrain/domain/skills/_promotion_thresholds.py`, `application/_skill_promotion_defaults.py`, `storage/_skill_promotion_sql.py`):** Updated `DefaultSwitchProposal.__post_init__`, `evaluate_default_switch_op`, `upsert_default_proposal_sql`, and `record_default_rejection_sql` to enforce `proposal_id.strip()` and reject `proposal_id.startswith("__owner__:")`; updated `read_default_prop_in_db` to return `None` when `not proposal_id.strip()` or `proposal_id.startswith("__owner__:")`.
- **Digest-Scoped Conflict & Rejection Guards (`src/superbrain/storage/_skill_promotion_sql.py`, `application/_skill_promotion_defaults.py`):** Updated `record_default_rejection_sql` (`existing.proposal_digest == rec.proposal_digest and existing.status != "pending_review"`), `reject_default_switch_op` (`existing.proposal_digest == expected_digest and existing.status != "pending_review"`), and `apply_default_switch_op` (`existing.proposal_digest == proposal.proposal_digest() and existing.status == "rejected"`). Checked `prepare_promotion_view_op` (`holds`, already digest-scoped).

### 3. Lens Table (`#691`)

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | `record_default_rejection_sql` inserts `applied_intents` markers and updates `skill_default_proposals` only when `existing.proposal_digest == rec.proposal_digest`. |
| 2 | Restore, rollback and migration rewind state | `holds` | Legacy bare rows resolve via `(proposal_id, owner_id)`; `__owner__:<len>:<owner_id>:<proposal_id>` is the sole owner-scoped PK encoding with zero schema change. |
| 3 | Old binaries, old data, version fences | `holds` | No schema or wire changes; explicit `None` in `evaluate_default_switch_op` continues auto-generating deterministic `proposal_id` while explicit `""`/`"   "` fails closed. |
| 4 | Every path to the same invariant | `fixed here` | Enforced `.strip()` + `__owner__:` across `DefaultSwitchProposal`, `evaluate_default_switch_op`, `upsert_default_proposal_sql`, `record_default_rejection_sql`, and `read_default_prop_in_db`; scoped conflict guards to exact `proposal_digest` across `record_default_rejection_sql`, `reject_default_switch_op`, and `apply_default_switch_op`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single-writer SQLite transaction protects `record_default_rejection_sql` and `upsert_default_proposal_sql`. |
| 6 | Authority, identity and scope | `fixed here` | `__owner__:` remains sole reserved owner-isolation key; terminal status of `D2` cannot mask or hijack `D1` rejection. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Explicit `""` and whitespace-only `proposal_id` fail closed (`INVALID_INPUT` / `None`). |
| 8 | What actually left, and to whom | `holds` | `read_default_prop_in_db("")` returns `None` without matching stray rows. |
| 9 | The world outside the daemon | `not applicable` | Pure string/SQL validation inside daemon boundaries. |
| 10 | Evidence and oracles | `fixed here` | Verified by `VERIFY_664_EDGES_OK`, `VERIFY_681_EDGES_OK` (including explicit `""`/`"   "` evaluation & lookup + rejecting `D1` with `approved` `D2` under same `proposal_id`), dual-Python `562 passed` suites, and `16/16` killed behavioral mutants (`M1`–`M16`, `rc=1`, controls `rc=0`). |
| 11 | The document agrees with itself | `fixed here` | Clarified `__owner__:` is the sole owner-scoped encoding (`A::p` never shipped in `5187987`) and refreshed Round-5 v8 verification receipts below. |

---

## Verification Receipts

- **RED Baseline (untouched `9a6a49f5`):** `test_sp4_remed_c_promotion.py` failed all 5 remediation tests (`F11`–`F15`).
- **Seal Verification (`test_lock.py check` against v8 manifest `sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, `310` files):**
  - Pre-suite & post-suite: `{"ok": true, "manifest_digest": "sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094", "files": 310}`.
  - Ledger `docs/notes/2026-12-10-sp4-remediation-ledger.md`, `tests/`, `pyproject.toml`, `.verification/task9-seal.json`, and `graphify-out/` unedited by Stream C.
- **Static & Hygiene Gates (`Py 3.14.3`, post final `#691` `src/` edit):**
  - `uv run ruff check src/` -> `All checks passed!` (`rc=0`)
  - `uv run mypy --strict src/` -> `Success: no issues found in 362 source files` (`rc=0`)
  - `uv run lint-imports` -> `Contracts: 2 kept, 0 broken.` (`362` files, `rc=0`)
  - Max LOC check across all `src/**/*.py` -> `OVER 600: []` (`rc=0`)
- **Python `3.14.3` GREEN Suites (v8 seal, post final `#691` `src/` edit):**
  - Edge probes + `test_sp4_remed_c_promotion`: `CONTROL: rc=0`, `CONTROL_EDGES: rc=0` (`VERIFY_664_EDGES_OK`), `CONTROL_EDGES681: rc=0` (`VERIFY_681_EDGES_OK`)
  - `test_sp4_remed_c_promotion.py` + `test_sp4_skill_promotion.py`: **`562 passed in 677.51s (0:11:17)`** (`rc=0`, pre/post `test_lock.py check` verified `ok: true`)
  - (Round-4 prior full 10-file regression & operator matrix on `1d878341`: `623 passed, 1 skipped in 807.48s`)
- **Python `3.11.9` GREEN Suites (`sp4-c-venv311`, v8 seal, post final `#691` `src/` edit):**
  - `VERIFY_664_EDGES_OK` + `VERIFY_681_EDGES_OK` + `test_sp4_remed_c_promotion.py` + `test_sp4_skill_promotion.py`: **`562 passed in 679.49s (0:11:19)`** (`rc=0`, pre/post `test_lock.py check` verified `ok: true`)
  - (Round-4 prior full 10-file regression & operator matrix on `1d878341`: `623 passed, 1 skipped in 784.29s`)
- **Isolated Single-Fault Behavioral Mutants (temp repo copy, `PYTHONDONTWRITEBYTECODE=1`, all 3 controls `rc=0`):** `16/16` killed (`rc=1`):
  - `M1_F11_skip_dormant_warning` (`_handoff_render.py`): `rc=1` (`AssertionError: 'pinned_variant_dormant'`, `1.65s`)
  - `M2_F12_ignore_proposed_scripted` (`_skill_promotion_variants.py`): `rc=1` (`BrainError: invalid_input: unactivated_scripted_resource`, `1.10s`)
  - `M3_F13_order_by_updated_at` (`storage/_skill_models.py`): `rc=1` (`AssertionError: 'var-b' != 'var-a'`, `0.81s`)
  - `M4_F14_double_insert_result` (`application/skill_promotion.py`): `rc=1` (`sqlite3.IntegrityError: UNIQUE constraint failed: skill_get_results.result_id`, `1.07s`)
  - `M5_F15_bypass_relpath_validation` (`domain/skills/promotion.py`): `rc=1` (`Failed: DID NOT RAISE BrainError`, `0.48s`)
  - `M6_664_F13_dormant_drops_default` (`storage/_skill_models.py`): `rc=1` (`AssertionError` on cleared active pointer + dormant initial default)
  - `M7_664_F15_allow_dup_operator_digest` (`application/_skill_promotion_operator.py`): `rc=1` (`AssertionError: duplicate resource digest in manifest should fail`)
  - `M8_681_1_skip_tx_claim_batch_approve` (`application/_skill_promotion_batch.py`): `rc=1` (`AssertionError` on post-approve status & mutual exclusion)
  - `M9_681_2_default_reject_skips_owner_check` (`application/_skill_promotion_defaults.py`): `rc=1` (`AssertionError: owner A rejecting owner B candidate_ref must fail`)
  - `M10_681_3_batch_reject_uses_caller_repo_id` (`application/_skill_promotion_batch.py`): `rc=1` (`AssertionError: expected '__batch_reject__'` in `skill_promotion_grants`)
  - `M11_681_4_hardcode_batch_view_high` (`application/_skill_promotion_operator.py`): `rc=1` (`AssertionError: plain C6 batch view expected risk_level=='low'`)
  - `M12_687_1_use_double_colon_key` (`storage/_skill_promotion_sql.py`): `rc=1` (`BrainError: revision_conflict: default_proposal_conflict` on pre-occupied `dave::p`)
  - `M13_687_2_check_row_before_rejection_marker` (`application/_skill_promotion_operator.py`): `rc=1` (`AssertionError: D1 expected 'rejected', got 'pending_review'`)
  - `M14_687_3_skip_missing_rev_low` (`application/_skill_promotion_operator.py`): `rc=1` (`AssertionError: missing revision expected risk_level=='high', got 'low'`)
  - `M15_691_1_allow_empty_eval_proposal_id` (`application/_skill_promotion_defaults.py`): `rc=1` (`AssertionError: evaluate_default_switch_op('') must fail with INVALID_INPUT`)
  - `M16_691_2_reject_conflict_ignores_digest` (`storage/_skill_promotion_sql.py`): `rc=1` (`BrainError: revision_conflict: default_proposal_not_pending`)
