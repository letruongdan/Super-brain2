# SP4 Remediation Stream C (`F11`–`F15`) Fix Notes & Evidence

- **Branch:** `swarm-sp4-stream-c-7eab64a5` (based on `9a6a49f5`, merged v7 oracle reseal `31badb5087458b86492da3da1728ce4a813ff244`)
- **Oracle Seal Manifest:** `sp4-remediation-test-seal.json` (`sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files)
- **Owned Implementation Surface (`src/`):**
  - `src/superbrain/domain/skills/promotion.py`
  - `src/superbrain/application/_approvals_actions.py`
  - `src/superbrain/application/_approvals_types.py`
  - `src/superbrain/application/_handoff_render.py`
  - `src/superbrain/application/_skill_promotion_batch.py`
  - `src/superbrain/application/_skill_promotion_operator.py`
  - `src/superbrain/application/_skill_promotion_variants.py`
  - `src/superbrain/application/approvals.py`
  - `src/superbrain/application/skill_promotion.py`
  - `src/superbrain/application/skills.py`
  - `src/superbrain/composition/review_cli_entry.py`
  - `src/superbrain/storage/_skill_models.py`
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
- **Activation & Operator Resolution (`src/superbrain/application/skills.py`, `approvals.py`, `_approvals_actions.py`, `_skills_activate.py`):** Updated `SkillService.find_proposal_revision` to resolve canonical 2-part `skill_activate.<skill_id>` unambiguously from pending revisions in `owner_id`, returning `None` cleanly (which `approvals.py` / `_approvals_actions.py` map to `ErrorCode.NOT_FOUND`) when missing; verified `activate_skill_revision` requires `ApprovalAction.SKILL_ACTIVATE` pinning full `SkillRef` + `closure_resource_digests`.
- **Selection, Read & Pin (`src/superbrain/storage/_skill_queries.py`, `domain/skills/eligibility.py`, `application/_skills_delivery.py`):** Verified `PENDING_APPROVAL` revisions never satisfy `is_served_by_selection` or `is_explicit_read_allowed` and are rejected by `prepare_skill_get_artifact`, `search_skills_readonly`, `pin_family`, and `read_head_row_in_tx` (`SkillStatus.ACTIVE` required). Checked batch promotion path (`_skill_promotion_batch.py`) which already lands scripted batch promotions into `PENDING_APPROVAL` (`holds`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `fixed here` | `tx_approve_variant_merge_status` and `promote_batch_to_owner_in_tx` execute together in the store transaction, and `is_promotion_grant_committed_in_store` recognizes `PENDING_APPROVAL` merged revisions (`status != 'rejected'`). |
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
- **Storage Default Query (`src/superbrain/storage/_skill_models.py`):** Fixed `read_owner_default_variant_sql` so unswitched owner-default fallback (`skill_default_proposals` has no `'approved'` row) orders owner heads by `CASE WHEN h.variant_key = 'default' THEN 0 ELSE 1 END, h.rowid ASC, h.variant_key ASC` (instead of `h.updated_at ASC`, which silently flipped `var-a` -> `var-b` when `var-a` updated to `rev 2`), while requiring `h.head_skill_id IS NOT NULL AND h.active_skill_id IS NOT NULL` (and `r.digest = h.head_digest`) so cleared/dormant non-active heads never hijack the active fallback prematurely when restoring.
- **Restore & Dormancy Paths (`src/superbrain/storage/_skill_ops.py`, `_skill_queries.py`, `application/_skill_promotion_dormant.py`, `_skill_promotion_defaults.py`):** Checked `transition_variant_dormancy_in_tx` (`_skill_ops.py`) preserves `h.rowid` when updating `active_skill_id`/`updated_at` on `skill_heads`; verified `apply_default_switch_op` writes an `'approved'` `skill_default_proposals` record without touching `skill_pins` for any repository. Checked `read_dormant_and_defaults_maps` (`_skill_models.py`) and `select_local` fallback ordering (`holds`).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | Approved default switches commit atomically into `skill_default_proposals` alongside policy grant consumption inside `tx_upsert_default_proposal`. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | Preserving insertion order via `h.rowid ASC` + `h.active_skill_id IS NOT NULL` keeps initial default invariant across head updates, dormancy sweep/restore cycles, and policy backup/restore reopens. |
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

## Verification Receipts

- **RED Baseline (untouched `9a6a49f5`):** `test_sp4_remed_c_promotion.py` failed all 5 remediation tests (`F11`–`F15`).
- **Seal Verification (`test_lock.py check` against v7 manifest `sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046`, `310` files):**
  - Pre-suite & post-suite: `{"ok": true, "manifest_digest": "sha256:5fdb410f398c63d0a7ccd68fd2b02294f260e655a0c9bd8fb02186cf1da30046", "files": 310}`.
  - Ledger `docs/notes/2026-12-10-sp4-remediation-ledger.md`, `tests/`, `pyproject.toml`, `.verification/task9-seal.json`, and `graphify-out/` unedited by Stream C.
- **Static & Hygiene Gates (`Py 3.14.3`):**
  - `uv run --locked --python 3.14 ruff check src/` -> `All checks passed!` (`rc=0`)
  - `uv run --locked --python 3.14 mypy --strict src/` -> `Success: no issues found in 361 source files` (`rc=0`)
  - `uv run --locked --python 3.14 lint-imports` -> `Contracts: 2 kept, 0 broken.` (`361` files, `rc=0`)
  - Max LOC check across all `src/**/*.py` -> `OVER 600: []` (`rc=0`)
- **Python `3.14.3` GREEN Suites:**
  - `test_sp4_remed_c_promotion.py` (v7 seal): **`5 passed in 6.89s`** (`rc=0`)
  - `test_sp4_skill_promotion.py` + `test_sp3_skill_delivery.py` + `test_sp3_skill_submission.py` + `test_sp3_skill_usage.py` + `test_sp3_skill_restore.py` + `test_sp3_skill_contract.py` + `test_review_apply_cli_and_operator.py` + `test_i3_2_operator_cli_regressions.py`: **`595 passed, 1 skipped in 1598.07s`** (`rc=0`, verified against locked `v5` prior to `v7` merge which modified only `test_sp4_remed_d_m2.py` and `test_sp4_remed_c_promotion.py`)
- **Python `3.11.9` GREEN Suites (`sp4-c-venv311`, v7 seal):**
  - `test_sp4_remed_c_promotion.py` (`py -3.11`): **`5 passed in 12.88s`** (`rc=0`)
  - Combined `test_sp4_remed_c_promotion.py` + `test_sp4_skill_promotion.py` + `test_sp3_skill_delivery.py` + `test_sp3_skill_submission.py` + `test_sp3_skill_usage.py` + `test_sp3_skill_restore.py` + `test_sp3_skill_contract.py` + `test_review_apply_cli_and_operator.py` + `test_i3_2_operator_cli_regressions.py`: **`600 passed, 1 skipped in 1531.60s (0:25:31)`** (`rc=0`, pre/post `test_lock.py check` verified `ok: true`)
- **Isolated Behavioral Mutants (temp repo copy, `PYTHONDONTWRITEBYTECODE=1`, control `rc=0`):** `5/5` killed (`rc=1`):
  - `M1_F11_skip_dormant_warning` (`_handoff_render.py`): `rc=1` (`AssertionError: 'pinned_variant_dormant' not in degraded_codes`, `5.08s`)
  - `M2_F12_ignore_proposed_scripted` (`_skill_promotion_variants.py`): `rc=1` (`BrainError: invalid_input: unactivated_scripted_resource`, `3.91s`)
  - `M3_F13_order_by_updated_at` (`storage/_skill_models.py`): `rc=1` (`AssertionError: 'var-b' != 'var-a'`, `2.57s`)
  - `M4_F14_double_insert_result` (`application/skill_promotion.py`): `rc=1` (`sqlite3.IntegrityError: UNIQUE constraint failed: skill_get_results.result_id`, `1.76s`)
  - `M5_F15_bypass_relpath_validation` (`domain/skills/promotion.py`): `rc=1` (`Failed: DID NOT RAISE BrainError`, `0.88s`)
