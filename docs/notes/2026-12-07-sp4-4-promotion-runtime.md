# SP4-4 · Promotion Runtime Implementation & Verification (`runtime` scope)

**Date:** 2026-12-08 · **Baseline (`B1`):** `a05642be2841c967ec996103fa575c1e0a352660` · **Branch:** `swarm-sp4-promotion-runtime-15668cb0` · **Scope:** **`runtime`** (`SP4_PROMOTION_SCOPE = "runtime"`)

## 1. Runtime Architecture & Owned Surface (`<= 600` LOC Verified)

SP4-4 transitions the `fixture`-scoped promotion contract (see [2026-12-06-sp4-4-promotion-test-pack.md](2026-12-06-sp4-4-promotion-test-pack.md)) onto live `SkillStore` (`v14`), `PolicyStore` (`v11`), `OperatorService`, `SkillService`, `ReviewApplyService`, `SkillPromotionService`, and `KernelBridge` transactions while respecting SP4-1 (`_policy_skill_review_restore.py` / `SkillService.__init__` backwards compatibility with `_daemon_handoff_factory.py`).

| Layer | File | LOC | Responsibility |
|---|---|---|---|
| Domain | `src/superbrain/domain/skills/promotion.py` | 465 | `CanonicalPromotionManifest`, `CanonicalPromotionItem`, `VariantMergeProposal`, `DefaultSwitchProposal`, approval message builders |
| Domain | `src/superbrain/domain/skills/_promotion_thresholds.py` | 241 | §19 `>= 5` MCP `ReadAck`, `>= 2` repos / `>= 3` tasks, exact cross-multiplied non-inferiority, `>= 90` idle-day dormancy check |
| Domain | `src/superbrain/domain/skills/_project_content.py` | 73 | §8.7 owner-scope identifier & absolute-path leak rejection |
| Domain | `src/superbrain/domain/skills/_md_commonmark.py` | 439 | Linear `O(N)` CommonMark block parser for §8.7 gate |
| Domain | `src/superbrain/domain/skills/_md_path_scan.py` | 532 | Linear `O(N)` HTML tag/attribute scanner & POSIX path prefilter |
| Ports | `src/superbrain/ports/_skill_ports.py` | 521 | SP4-4 skill storage/record/query port interfaces & DTOs |
| Ports | `src/superbrain/ports/skills.py` | 597 | Re-exported SP4-4 grant/merge/default/dormant port contracts |
| Application | `src/superbrain/application/skill_promotion.py` | 593 | `SkillPromotionService`, `SkillPromotionDeliveryMixin`, `read_private_evidence` ACL & quarantine check |
| Application | `src/superbrain/application/_skill_promotion_batch.py` | 350 | Single-tx batch promotion, crashpoints, store-first `reconcile_pending_promotions_op` |
| Application | `src/superbrain/application/_skill_promotion_eval.py` | 596 | Closure integrity, shared grant-commit guards, sealed canonical-bytes `VerifiedOperatorPromotionProof`, SSH/operator enforcement, lineage/quarantine checks |
| Application | `src/superbrain/application/_skill_promotion_variants.py` | 541 | Private variant merge proposal/approval, reserved `"default"` block, closure verification |
| Application | `src/superbrain/application/_skill_promotion_defaults.py` | 361 | Owner default switch evaluation, non-colliding `proposal_id`, closure & approval commit |
| Application | `src/superbrain/application/_skill_promotion_dormant.py` | 144 | `90d` idle dormant sweep & owner recovery with mandatory policy DR-lock/epoch guards |
| Application | `src/superbrain/application/_skill_promotion_operator.py` | 539 | Operator challenge preparation, proof-bound commit dispatch, strict `owner_id`/`store_id`/payload validation, pinned-dormant helpers |
| Application | `src/superbrain/application/skills.py` | 586 | Parallel repo `X`/`Y` skill fork & revision effect preparation |
| Application | `src/superbrain/application/approvals.py` | 537 | `OperatorService` off-thread signature verification & canonical-message promotion nonce tracking |
| Application | `src/superbrain/application/_approvals_actions.py` | 315 | `skill_promote` prepare & sealed canonical-message proof commit dispatch |
| Application | `src/superbrain/application/_approvals_types.py` | 556 | `SkillPromotionOperatorPort` & HIGH-risk challenge builders |
| Application | `src/superbrain/application/review_apply.py` | 493 | Q25 pre-approval `INVALID_INPUT` (`skill_sync`/`skill*`) & `UNSAFE_PATH` harness skill dir checks |
| Composition | `src/superbrain/composition/operator_entry.py` | 284 | Operator promotion action wiring |
| Storage | `src/superbrain/storage/_policy_skill_promotion.py` | 406 | `PolicySkillPromotionMixin` (`skill_promotion_grants` + `skill_promotion_grant_items` open/end/read + `check_principal_repo_active`) |
| Storage | `src/superbrain/storage/_policy_skills.py` | 545 | `PolicySkillMixin` composing promotion grant & signer/quarantine/revocation gates |
| Storage | `src/superbrain/storage/skills.py` | 597 | `SkillStore` batch/merge/default/dormant persistence APIs |
| Storage | `src/superbrain/storage/_skill_models.py` | 598 | SQL helpers for scope heads, private `Evidence` ACL (`(owner_id, repo_id)`), BFS merge/base lineage, telemetry queries |
| Storage | `src/superbrain/storage/_skill_ops.py` | 597 | Single-tx batch promotion, default switch, read-time `now_iso` dormancy refresh & conflict guards |
| Storage | `src/superbrain/storage/_skill_queries.py` | 599 | Closure verification, ancestor/evidence quarantine checks, non-downgrade default upsert, store-commit grant check |
| Tests/Support | `tests/support/_sp4_runtime_proxies.py`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py` | — | Live `SkillStore` + `PolicyStore` proxies & `556` integration tests (`runtime` scope) |

All `src/**/*.py` files were verified `<= 600` LOC (`OVER600: []`, max `599` LOC).

## 2. Core Guarantees Implemented & Verified

1. **Single-Tx Atomic Batch Promotion (`X` -> `owner`) & Evidence Privacy Isolation:**
   - `CanonicalPromotionManifest` binds every `SkillRef`, `group_id`, `variant_id`, `closure_resource_digests`, and `expected_owner_head_ref` under `ApprovalAction.SKILL_PROMOTE` (`HIGH`).
   - `consume_approval_and_open_skill_promotion_grant` verifies signer, nonce, `trust_generation`, live `restore_epoch`, and DR lock before opening a `skill_promotion_grants` (`status='open'`) + `skill_promotion_grant_items` intent.
   - `_skill_promotion_batch.py`, `_skill_promotion_variants.py`, and `_skill_promotion_defaults.py` all share `verify_restore_epoch_parity`, `verify_open_promotion_grant_before_commit`, `abort_uncommitted_promotion_grant`, and `store_committed` tracking: post-commit grant-close failures never revert committed grants to `'aborted'`, `'invalidated_by_restore'` is never overwritten or masked, and `reconcile_pending_promotions_op` uses `SkillStore.is_promotion_grant_committed_in_store` uniformly across batch, `__variant_merge__`, and `__default_switch__` grants.
   - Any drift across any item (head change, epoch bump, closure tamper, revoked signer, quarantined digest, restricted lineage, policy flag disabled, §8.7 project content violation) aborts the whole batch so zero owner heads or repo scopes change.
2. **Pre-Approval Q25 Guard (`review_apply.py`):**
   - `ReviewApplyService.create_proposal` rejects `kind` targeting `skill_sync` / `skill_promote` / `skill_activate` with `ErrorCode.INVALID_INPUT` and harness skill directories (`skill_sync/...`, `.claude/skills/...`, `.codex/skills/...`) with `ErrorCode.UNSAFE_PATH` before approval or file staging.
3. **Private Variant Merges (`skill_variant_merges`) & Full Transitive Lineage Propagation:**
   - `propose_variant_merge_op` records `diff_vs_a`, `diff_vs_b`, `merged_lineage_json`, `closure_resource_digests_json`, and `proposal_digest` with zero modification to existing heads, pins, or owner default. `approve_variant_merge_op` re-checks lineage, closures, quarantine/revocation, owner §8.7 gate, and signer before creating the merged owner variant while keeping existing pins and default intact.
   - `collect_transitive_ancestors_sql`, `read_skill_evidence_lineage_sql`, and `SkillStore.has_blocked_skill_ancestors` walk `base_ref` and approved owner-scoped `skill_variant_merges` (`source_a_ref`, `source_b_ref`, including nested `merge(merge(a, b), c)`) so post-merge revocation, quarantine, tombstone, or restriction of any `OWNER` or `PROJECT` ancestor blocks downstream `evaluate_default_switch_op`, `apply_default_switch_op`, `restore_dormant_variant_op`, `is_pinned_dormant_eligible`, `propose_variant_merge_op`, `approve_variant_merge_op`, and `promotion_queue`.
4. **Locked §19 Owner Default Switch (`skill_default_proposals`) & `90d` Dormant State Machine (`skill_dormant_states`):**
   - `summarize_default_metrics` counts only verified MCP `ReadAck`s on active owner deliveries (`valid_read_ack_count >= 5`), explicitly excluding `ServedReceipt`-only events, `local_file`, and `mcp_explicit` reads; requires `distinct_repos >= 2` or `distinct_tasks >= 3`; and enforces exact integer cross-multiplication `candidate_succeeded * default_total >= default_succeeded * candidate_total`. Approval never shifts `skill_pins`.
   - `sweep_dormant_variants_op` (when policy-bound via `SkillPromotionService`) and `restore_dormant_variant_op` both fail closed under DR lock (`POLICY_UNAVAILABLE`) or store/policy `restore_epoch` mismatch (`REVISION_CONFLICT`). Active owner variants transition to `'dormant'` strictly at `(now - last_activity_at) >= timedelta(days=90)` (`89d` stays `'active'`), preserving pins with `pinned_variant_dormant` warnings while recovering to `'active'` (`recovered_at`, `recovered_by`) after checking revocation, quarantine, and lineage.

## 3. TDD & Behavioral Verification Receipts

### 3.1 Original RED -> GREEN Progression
- **Original fixture RED:** `tests/integration/test_sp4_skill_promotion.py:223` (`assert SP4_PROMOTION_SCOPE == "runtime"`) failed `AssertionError: assert 'fixture' == 'runtime'` on baseline fixture wiring prior to runtime migration.
- **Runtime migration intermediate REDs resolved cleanly:**
  - Full live conversion run (`task-1595`): `531 passed, 15 failed` across `test_sp4_skill_promotion.py`, all fixed and verified across targeted clusters (`43 passed in 73.70s`, `task-1734`).
  - Initial SP4-4 end-to-end runtime anchor extension (`task-1813` -> `task-1902`): **`5 passed, 546 deselected in 9.82s`** (`636 passed, 1 skipped` on Py `3.14.3` & `3.11.9` at `7aca5ec`).
- **Stage-1 `#404` REDs -> GREEN:**
  - Three new runtime regression tests (`test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default`, `test_sp4_4_r1_f2_dormant_dr_lock_and_epoch_mismatch`, `test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors`) verified all 3 Stage-1 findings, adjacent variants, and Minors #1/#2 (`task-2248`: **`3 passed, 551 deselected in 20.58s`**).
- **Stage-2 `#424` & `#451` REDs -> GREEN:**
  - Intermediate telemetry drift ordering failure caught on `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` (`task-2502`, fixed by ordering `candidate_closure_digests` vs `default_switch_evidence_drifted` checks in `_skill_promotion_defaults.py`, `task-2508`: **`20 passed, 534 deselected in 48.02s`**).
  - Full Stage-2 R1 & R2 regression tests `test_sp4_4_stage2_codex_r1_fixes` and `test_sp4_4_stage2_codex_r2_fixes` verify all `#424` and `#451` findings across live `SkillStore`, `PolicyStore`, `OperatorService`, and `SkillPromotionService` (`2 passed, 554 deselected in 6.55s`, `task-2728`).

### 3.2 Isolated Single-Fault Behavioral Mutations (`tests/integration/test_sp4_skill_promotion.py`)
Executed via isolated temporary single-fault mutations with SHA-256 byte-for-byte restoration (`task-2256` & `run_m9.py`):

| ID | Fault Injected (1 fault per run) | Target Filter | Result | Observed Failure Summary |
|---|---|---|---|---|
| `M1` | `_skill_promotion_batch.py`: skip `_validate_batch_preconditions` resource/quarantine checks for `idx > 0` | `test_sp4_4_atomic_batch_reject_on_drift_and_quarantine` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:7599` (`1 failed, 553 deselected in 1.43s`) |
| `M2` | `_skill_promotion_eval.py`: add `ignored_served + ignored_local` into `valid_read_ack_count` | `test_sp4_4_variant_merge_default_threshold_and_dormant` | **KILLED (`rc=1`)** | `AssertionError: assert (not True)` at `:7711` (`valid_read_ack_count=14` accepted, `1 failed`) |
| `M3` | `_promotion_thresholds.py`: off-by-one `valid_read_ack_count < config.min_read_acks - 1` | `test_default_switch_threshold_boundary_read_ack_only` | **KILLED (`rc=1`)** | `2 failed, 4 passed, 548 deselected in 12.38s` (`offset=-1` wrongly `eligible=True`) |
| `M4` | `_promotion_thresholds.py`: off-by-one `timedelta(days=config.idle_days - 1)` | `test_dormant_idle_threshold_and_restore_without_shifting_pins` | **KILLED (`rc=1`)** | `2 failed, 4 passed, 548 deselected in 4.14s` (`89d`/`29d` marked dormant at `:1935`) |
| `M5` | `_promotion_thresholds.py`: `is_success_rate_non_inferior` always returns `True` | `test_sp4_4_crash_recovery_policy_restore_reopen_and_kernel_bridge_outcomes` | **KILLED (`rc=1`)** | `AssertionError: assert (not True)` at `:8119` (`0.6 < 1.0` wrongly `eligible=True`) |
| `M6` | `_skill_models.py`: drop `AND ep.repo_id = ?` in `read_private_evidence_sql` | `test_sp4_4_batch_promotion_and_evidence_isolation` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:7504` (repo `Y` read repo `X` private evidence) |
| `M7` | `review_apply.py`: bypass `_check_q25` harness skill dir & internal target guard | `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:1443` (`1 failed, 553 deselected in 0.66s`) |
| `M9a` | `_skill_promotion_batch.py`: move `end_skill_promotion_grant("committed")` inside `try:` and abort unconditionally on `Exception` | `test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default` | **KILLED (`rc=1`)** | `AssertionError: assert ['...'] == []` at `:8176` (`aborted_calls` triggered post-commit, `0.84s`) |
| `M9b` | `_skill_queries.py`: return `False` for `__variant_merge__` in `is_promotion_grant_committed_in_store` | `test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default` | **KILLED (`rc=1`)** | `AssertionError: assert (1 == 1 and 'aborted' == 'committed')` at `:8205` (`1.37s`) |
| `M10` | `_skill_promotion_dormant.py`: bypass `policy.is_skill_serving_blocked_by_dr_lock(live_epoch)` | `test_sp4_4_r1_f2_dormant_dr_lock_and_epoch_mismatch` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:8379` (`1 failed, 553 deselected in 2.81s`) |
| `M11` | `_skill_models.py`: omit `queue.extend((m_rec.source_a_ref, m_rec.source_b_ref))` in `collect_transitive_ancestors_sql` | `test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors` | **KILLED (`rc=1`)** | `AssertionError` missing `('skill', 'sk-n-pabase')` in `p2.merged_lineage` at `:8496` (`1.31s`) |
| `M12` | `_skill_promotion_eval.py`: bypass `anc_blocked(ref)` (`has_blocked_skill_ancestors`) in `has_restricted_skill_lineage` | `test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors` | **KILLED (`rc=1`)** | `AssertionError: assert (not True)` at `:8608` (post-merge revoked source `var-b2` passed `evaluate_default_switch`, `4.55s`) |
| `M8` | `_skill_promotion_eval.py`: skip `if meta.digest and policy.is_quarantined(meta.digest):` check | `test_sp4_4_atomic_batch_reject_on_drift_and_quarantine` | *Defense-in-depth note* (`rc=0`) | Storage CAS `read_held_blob` in `SkillStore` independently blocks quarantined blob reads (`verify_revision_closure_intact` rejects even if precheck skipped) |
| `M13` | `_skill_promotion_batch.py`: check `policy.is_skill_serving_blocked_by_dr_lock(live_epoch)` before `is_promotion_grant_committed_in_store(grant)` in `reconcile_pending_promotions_op` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Post-commit batch/merge/default open grant wrongly reconciled to `'aborted'` under post-commit DR lock (`1 failed, 554 deselected in 1.33s`, `task-2622`) |
| `M14` | `_skill_promotion_defaults.py`: revert auto `proposal_id` to static `def-{owner_id}-{group_id}-{candidate_variant}` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | `A -> B -> A -> B` default switch collided with prior `'approved'` `proposal_id` (`1 failed, 554 deselected in 4.81s`, `task-2622`) |
| `M14b` | `_skill_queries.py`: bypass conflict detection in `tx_upsert_default_proposal` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | `conflict_rec` overwrite did not raise `BrainError(REVISION_CONFLICT)` (`1 failed, 554 deselected in 4.96s`, `task-2622`) |
| `M15` | `_skill_promotion_defaults.py`: omit `live_prop.candidate_closure_digests != proposal.candidate_closure_digests` check | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Tampered `candidate_closure_digests` failed downstream mismatch instead of rejecting closure change cleanly (`1 failed, 554 deselected in 3.80s`, `task-2622`) |
| `M16` | `skill_promotion.py`: skip `self._policy.check_principal_repo_active(...)` in `read_private_evidence` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Same-owner cross-repo principal without `repo_grant` read private evidence (`1 failed, 554 deselected in 5.28s`, `task-2622`) |
| `M17` | `_skill_queries.py`: skip `read_skill_evidence_lineage_sql` quarantine check in `has_blocked_skill_ancestors` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Quarantined `Evidence` digest not blocked in `has_blocked_skill_ancestors` (`1 failed, 554 deselected in 5.26s`, `task-2622`) |
| `M18` | `_skill_promotion_variants.py`: disable `new_variant_id == "default"` guard in `propose_variant_merge_op` | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Merge targeting `"default"` was accepted at propose (`1 failed, 554 deselected in 5.51s`, `task-2622`) |
| `M19` | `_skill_ops.py`: revert `observed_at_iso=now_iso` back to `observed_at_iso=str(row[0])` (`d.delivered_at`) | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Active owner variant read at `+60d` swept dormant at `+100d` (`40d` after read) (`1 failed, 554 deselected in 5.37s`, `task-2622`) |
| `M20` | `_skill_promotion_eval.py`: return cleanly when `ssh_verifier is None` on SSH channel | `test_sp4_4_stage2_codex_r1_fixes` | **KILLED (`rc=1`)** | Direct promotion with `ssh_verifier=None` bypassed verification (`1 failed, 554 deselected in 3.78s`, `task-2622`) |
| `M21` | `_skill_promotion_eval.py`: replace `VerifiedOperatorPromotionProof.__init__` rejection with no-op `pass` | `test_sp4_4_stage2_codex_r2_fixes` | **KILLED (`rc=1`)** | Caller-constructed `VerifiedOperatorPromotionProof()` was not rejected (`1 failed, 555 deselected in 0.79s`, `task-2733`) |
| `M21b` | `_skill_promotion_eval.py`: omit `self._msg_bytes == approval.canonical_bytes()` inside `VerifiedOperatorPromotionProof.matches` | `test_sp4_4_stage2_codex_r2_fixes` | **KILLED (`rc=1`)** | Same-nonce `subject_id` substitution bypassed `verify_approval_signature` (`1 failed, 555 deselected in 0.81s`, `task-2733`) |
| `M21c` | `_approvals_actions.py`: key `_verified_promotions` by `pending.message.nonce` instead of `pending.message.canonical_bytes()` | `test_sp4_4_stage2_codex_r2_fixes` | **KILLED (`rc=1`)** | Same-nonce `PendingApprovalCall` swap bypassed `OperatorService.commit_call` (`1 failed, 555 deselected in 0.83s`, `task-2733`) |
| `M22` | `_skill_queries.py`: drop `rec.status != "approved"` from `tx_upsert_default_proposal` conflict guard | `test_sp4_4_stage2_codex_r2_fixes` | **KILLED (`rc=1`)** | Same-`proposal_id` / same-`approval_id` downgrade to `'pending_review'` was not blocked (`1 failed, 555 deselected in 0.90s`, `task-2733`) |
| `M23` | `_skill_promotion_operator.py`: revert explicit `owner_id`/`store_id` validation to `str(payload.get(...))` | `test_sp4_4_stage2_codex_r2_fixes` | **KILLED (`rc=1`)** | Non-str/empty `owner_id` / `store_id` coerced silently instead of raising `INVALID_INPUT` (`1 failed, 555 deselected in 0.91s`, `task-2733`) |

### 3.3 Post-Final-Edit Static & Dual-Python Verification Matrix
All checks below ran after the final `.py` code/test edit (`task-2728` / `task-2738`):

| Gate | Environment / Invocation | Outcome |
|---|---|---|
| File LOC Cap (`<= 600`) | `src/**/*.py` line count check | `OVER600: []` (max `599`) |
| Lint | `uv run ruff check src tests scripts` | `All checks passed!` |
| Strict Typing | `uv run mypy --strict src tests scripts` | `Success: no issues found in 651 source files` |
| Architecture Boundaries | `uv run lint-imports` | `Analyzed 348 files, 2435 dependencies` · `Contracts: 2 kept, 0 broken` |
| 10-Suite Matrix (Py `3.14.3`) | `uv run pytest` (`test_imports.py`, `test_t9_ci_seal.py`, `test_sp3_skill_contract.py`, `test_sp3_skill_restore.py`, `test_sp4_review_admission.py`, `test_review_apply_cli_and_operator.py`, `test_sp3_skill_submission.py`, `test_sp3_skill_delivery.py`, `test_sp3_skill_usage.py`, `test_sp4_skill_promotion.py`) | **`641 passed, 1 skipped in 848.73s`** (`task-2738`) |
| 10-Suite Matrix (Py `3.11.9`) | `venv311` (`PYTHONPYCACHEPREFIX` isolated, `cpython-311` `.pyc` cleared, `PYTHONPATH=<ws>\src;<ws>`) same 10 files | **`641 passed, 1 skipped in 858.40s`** (`task-2738`; sole skip: `tests/storage/test_sp3_skill_restore.py:3004: OS symlink creation unavailable in non-CI host: OSError`) |

*(Note: `test_sp4_skill_promotion.py` accounts for all `556` runtime SP4-4 tests within the `641`-passed total; `test_sp3_skill_restore.py:3004` is the sole host OS symlink skip on Windows non-CI hosts.)*

## 4. 11-Lens Self-Audit Table

| # | Lens | Status | Concrete SP4-4 Check / Justification |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | `consume_approval_and_open_skill_promotion_grant` writes an `'open'` `skill_promotion_grants` + `skill_promotion_grant_items` intent before `SkillStore` commit; `store_committed = True` gates `abort_uncommitted_promotion_grant`, crashpoints (`after_policy_before_head_commit`, `after_head_commit_before_grant_end`) + `reconcile_pending_promotions_op` converge deterministically across batch, `__variant_merge__`, and `__default_switch__`. |
| 2 | Restore, rollback and migration rewind state | `holds` | Policy grants carry `restore_epoch` + `trust_generation`; `restore_policy` marks open grants `'invalidated_by_restore'` (SP4-1 hook `_policy_skill_review_restore.py` preserved untouched), `verify_open_promotion_grant_before_commit` & `end_skill_promotion_grant` refuse `'invalidated_by_restore'` without masking/aborting, and dormancy sweep/restore enforce store/policy `restore_epoch` parity. |
| 3 | Old binaries, old data, version fences | `holds` | Uses existing SP4-1 locked schema (`SkillStore v14`, `PolicyStore v11`, `SP4_4_SHARED_TABLES`) with zero migration edits; `PROMOTION_MANIFEST_SCHEMA_VERSION = 1` and `RISK_POLICY_VERSION` checks fail closed (`UNSUPPORTED_VERSION`) on mismatched payload versions. |
| 4 | Every path to the same invariant | `holds` | Grant-commit fencing (`verify_restore_epoch_parity`, `verify_open_promotion_grant_before_commit`, `abort_uncommitted_promotion_grant`), DR lock/epoch guards (`sweep_dormant_variants_op`, `restore_dormant_variant_op`), transitive merge lineage checks (`collect_transitive_ancestors_sql`, `has_blocked_skill_ancestors`), and Q25 harness skill path checks (`review_apply.py` + `core/proposals.py`) run uniformly across every caller. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single writer lease fencing (`live_restore_epoch`, SQLite transactions, optimistic `expected_owner_head_ref` & `expected_base_head_ref` checks) prevents concurrent race commits; `_md_commonmark.py` + `_md_path_scan.py` enforce linear `O(N)` bounds on §8.7 HTML/Markdown scans. |
| 6 | Authority, identity and scope | `holds` | Caller identity is bound to server-verified `Principal` (`CLI_HARNESS_ID` required for owner actions; repo `X`/`Y` ownership checked against `policy.repo_policy_flags`); `Evidence` lookups enforce `(owner_id, repo_id)` ACL in SQL; merge lookups bind `(owner_id, group_id, new_skill_id, new_variant_id, merged_ref_digest)`. |
| 7 | Fail closed at limits and on the unknown | `holds` | Unknown/restricted lineage or blocked merge ancestors raise `QUARANTINED`, malformed JSON/depths/duplicate keys/bool payload ints (`_require_non_bool_int`) raise `INVALID_INPUT`, missing policy/DR lock raises `POLICY_UNAVAILABLE`, and HTML wrapper depth caps (`_MAX_WRAPPER_PASSES`) fail closed. |
| 8 | What actually left, and to whom | `holds` | Repo `X` -> `owner` promotion keeps `Evidence` repo-scoped (never readable by repo `Y`), §8.7 gate blocks workspace identifiers/absolute paths on owner promotion/merge/default switch, and dormant/revoked/quarantined artifacts (including descendants of revoked/quarantined merge sources) redact/block reads. |
| 9 | The world outside the daemon | `holds` | Pre-approval Q25 (`review_apply.py` + `core/proposals.py`) rejects any `ChangeProposal` targeting `.claude/skills`, `.codex/skills`, `skill_sync`, or internal store dirs (`UNSAFE_PATH` / `INVALID_INPUT`), ensuring zero outside writes into harness skill directories (`Case 92` checked on disk). |
| 10 | Evidence and oracles | `holds` | Verified via `556` live-runtime SP4-4 tests (including Stage-2 `#424` and `#451` regressions + positive/negative twins, `<= 600` LOC), isolated fault mutants (`M1..M7`, `M9a`, `M9b`, `M10..M23` killed, `M8` CAS note), and `641 passed, 1 skipped` parity across Python `3.14.3` and `3.11.9`. |
| 11 | The document agrees with itself | `fixed here` | File inventory, exact LOC, test counts, mutant IDs (`M1..M7`, `M9a`, `M9b`, `M10..M23` killed, `M8` CAS note), Stage-1 `#404`, Stage-2 R1 `#424`, and Stage-2 R2 `#451` 3-part Fix Notes, plus cross-reference in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` match the observed repository state verbatim. |

## 5. Stage-1 `#404` 3-Part 11-Lens Fix Notes (`@reviewer`)

### Finding #1 (Lens 1 & Lens 4: Post-commit grant-close failures preserve open grants; reconciliation commits batch, merge, and default grants uniformly)
1. **Invariant:** Once a promotion store transaction commits, any subsequent failure or crash before closing `skill_promotion_grants` must leave the grant open (never marking it `"aborted"` and never overwriting `"invalidated_by_restore"`), and crash reconciliation must evaluate the durable `SkillStore` commit state across every promotion grant action rather than assuming `grant.items` is non-empty.
2. **Sibling sweep:** Audited all three `skill_promotion_grants` commit flows and recovery in `src/superbrain/application/`:
   - Extracted shared `verify_restore_epoch_parity`, `verify_open_promotion_grant_before_commit`, and `abort_uncommitted_promotion_grant` in `_skill_promotion_eval.py` (`PromotionGrantAuthorityPort`).
   - Updated `commit_batch_promotion_op` (`_skill_promotion_batch.py`), `approve_variant_merge_op` (`_skill_promotion_variants.py`), and `apply_default_switch_op` (`_skill_promotion_defaults.py`) uniformly: all three now check store/policy `restore_epoch` parity before opening the grant, re-verify `cur_grant.status` (surfacing `"promotion grant invalidated by restore"` when `"invalidated_by_restore"`), `restore_epoch`, `trust_generation`, DR lock, and signature before entering `store.transaction()`, track `store_committed = False` -> `True` immediately upon `with store.transaction()` exit, trigger `abort_uncommitted_promotion_grant` (aborting strictly iff `cur.status == "open"`) only when `not store_committed`, invoke post-commit `end_skill_promotion_grant(..., status="committed")` and `read_revision_by_ref` outside the uncommitted abort path, and cover both pre-commit and post-commit crashpoints (`fixed here`).
   - Updated `reconcile_pending_promotions_op` (`_skill_promotion_batch.py`) and added `SkillQueryMixin.is_promotion_grant_committed_in_store` (`_skill_queries.py`) so `"__variant_merge__"` checks approved `skill_variant_merges` (`owner_id`, `approval_id`, `proposal_digest`) joined to active owner `skill_revisions`, `"__default_switch__"` checks approved `skill_default_proposals` (`owner_id`, `approval_id`, `proposal_digest`), and batch/activation items check every `grant.items` active owner `skill_revisions` row (`fixed here`).
   - Checked `_skill_promotion_dormant.py` (`sweep_dormant_variants_op`, `restore_dormant_variant_op` — uses single `SkillStore` tx with no two-phase `skill_promotion_grants` row — holds) and `SkillService.activate_skill` in `_skills_activate.py` (delegates to separate `skill_activation_grants` flow outside SP4-4 promotion grants — holds).
   - Added `test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default` covering post-commit grant-close errors across all 3 flows, pre-commit `"invalidated_by_restore"` non-overwrite, and real subprocess crashpoints for merge and default, plus mutants `M9a` & `M9b` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `fixed here` (`store_committed = True` after `store.transaction()` exit + `SkillStore.is_promotion_grant_committed_in_store` in `reconcile_pending_promotions_op` handle crashpoints across batch, merge, and default switch cleanly).
   2. Restore, rollback and migration rewind state: `fixed here` (`verify_open_promotion_grant_before_commit` raises explicit `"promotion grant invalidated by restore"` and `abort_uncommitted_promotion_grant` skips non-`"open"` grants so `"invalidated_by_restore"` is never overwritten or masked).
   3. Old binaries, old data, version fences: `holds` (no schema migration edits; uses `skill_promotion_grants`, `skill_variant_merges`, and `skill_default_proposals` columns locked in SP4-1 `v14`/`v11`).
   4. Every path to the same invariant: `fixed here` (batch promotion, variant merge, and default switch now invoke the exact same shared helpers `_skill_promotion_eval.verify_*` / `abort_uncommitted_promotion_grant` and unified reconciliation in `_skill_queries.is_promotion_grant_committed_in_store`).
   5. Concurrency, shutdown and cutoffs: `holds` (single-tx SQLite commit with lease fencing keeps state atomic before `store_committed = True`; no new locks or unbounded waits introduced).
   6. Authority, identity and scope: `fixed here` (pre-commit re-verification checks `cur_grant.trust_generation`, `restore_epoch`, DR lock, and live signer across batch, merge, and default switch; reconciliation binds `grant.owner_id`, `grant.approval_id`, and `grant.manifest_digest`).
   7. Fail closed at limits and on the unknown: `fixed here` (`cur_grant is None` and empty/missing store rows fail closed to `REVISION_CONFLICT` or `"aborted"`, never `"committed"`).
   8. What actually left, and to whom: `holds` (promotion grants and reconciler inspect local authority/store metadata only without changing outbound artifact projections).
   9. The world outside the daemon: `holds` (subprocess crashpoints test real SQLite reopen persistence on disk without altering harness skill directories).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default` exercises real `PolicyStore`/`SkillStore` failures + 4 subprocess crashpoints; mutants `M9a` and `M9b` killed in `0.84s` / `1.37s`).
   11. The document agrees with itself: `fixed here` (§1, §2.1, §3.2 `M9a`/`M9b`, and this Fix Note match the exact helper names and file/test counts).

### Finding #2 (Lens 4 & Lens 2: `restore_dormant_variant_op` and `sweep_dormant_variants_op` enforce DR lock and `restore_epoch` parity)
1. **Invariant:** No dormant-variant lifecycle transition (`sweep_dormant_variants_op` or `restore_dormant_variant_op`) may mutate active serving state or `skill_dormant_states` while `is_skill_serving_blocked_by_dr_lock` holds or when store and policy `restore_epoch` values diverge.
2. **Sibling sweep:** Audited every owner serving/lifecycle entrypoint in `src/superbrain/application/`:
   - Extracted `_require_dormant_policy_unlocked(skills, policy)` in `_skill_promotion_dormant.py` calling shared `verify_restore_epoch_parity` (`ErrorCode.REVISION_CONFLICT`, `"stale_restore_epoch"`) and `policy.is_skill_serving_blocked_by_dr_lock(live_epoch)` (`ErrorCode.POLICY_UNAVAILABLE`, `"policy_locked"`) before any DB mutation in BOTH `restore_dormant_variant_op` AND `sweep_dormant_variants_op` (`fixed here`).
   - Wired `SkillPromotionService.sweep_dormant_variants` (`skill_promotion.py`) to pass `policy=self._policy` into `sweep_dormant_variants_op` (`fixed here`).
   - Checked siblings `commit_batch_promotion_op` (`_skill_promotion_batch.py`), `approve_variant_merge_op` (`_skill_promotion_variants.py`), `apply_default_switch_op` (`_skill_promotion_defaults.py`), `render_pinned_dormant_artifact_ok` (`_skill_promotion_operator.py:467`), and `SkillQueryMixin.resolve_skill_source_for_egress` (`_skill_queries.py`) — all enforce DR lock (`holds`).
   - Added `test_sp4_4_r1_f2_dormant_dr_lock_and_epoch_mismatch` and mutant `M10` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (DR lock and epoch parity check run prior to opening the single SQLite transaction in both sweep and restore, leaving zero partial dormant rows on refusal).
   2. Restore, rollback and migration rewind state: `fixed here` (store/policy `restore_epoch` divergence blocks both `sweep_dormant_variants_op` and `restore_dormant_variant_op` with `REVISION_CONFLICT` until reconciled).
   3. Old binaries, old data, version fences: `holds` (`policy_state` / `restore_epoch` file format unchanged from SP4-1 baseline).
   4. Every path to the same invariant: `fixed here` (`_require_dormant_policy_unlocked` enforces identical DR-lock and epoch checks across both dormant sweep and dormant recovery, matching batch/merge/default switch).
   5. Concurrency, shutdown and cutoffs: `holds` (single short read check before transaction; no locks or blocking subprocesses added).
   6. Authority, identity and scope: `fixed here` (`require_owner_cli` + DR-lock + epoch verification protect owner-wide active revision transitions cleanly).
   7. Fail closed at limits and on the unknown: `fixed here` (any epoch mismatch or active DR repair lock fails closed immediately before modifying `skill_revisions`, `skill_heads`, or `skill_dormant_states`).
   8. What actually left, and to whom: `holds` (reactivating a blocked/DR-locked variant stays denied so dormant variants cannot leak back into unpinned work deliveries under DR lock).
   9. The world outside the daemon: `holds` (reads live `restore_epoch` file via existing `read_restore_epoch` path guard without touching harness files).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_r1_f2_dormant_dr_lock_and_epoch_mismatch` tests both sweep & restore under DR lock + epoch split + positive twin; mutant `M10` killed in `2.81s`).
   11. The document agrees with itself: `fixed here` (§1, §2.4, §3.2 `M10`, and this Fix Note match the verified code and tests).

### Finding #3 (Lens 4 & Lens 6 + Minors #1/#2: Transitive merge lineage & source revocation/quarantine propagation across nested merges and all promotion/restore/serving gates)
1. **Invariant:** Merged owner revisions must preserve full transitive `skill` and `evidence` lineage across `base_ref` and contributing `skill_variant_merges` sources so post-merge revocation, quarantine, tombstone, CAS tampering, or restriction of any ancestor blocks every downstream evaluation, merge, default switch, restore, and pinned-dormant gate.
2. **Sibling sweep:** Audited every lineage, merge, restriction, and payload parser path across storage, application, and test proxies:
   - Storage (`_skill_models.py`, `_skill_queries.py`): introduced `collect_transitive_ancestors_sql(conn, ref)` performing diamond-safe BFS across BOTH `skill_revisions.base_ref` AND owner-matched approved `skill_variant_merges` (`owner_id`, `group_id`, `new_skill_id`, `new_variant_id`, `merged_ref_digest`, `status='approved'`, pushing `source_a_ref` & `source_b_ref`) so nested merges `merge(merge(a, b), c)` and patches branched from merges preserve every `PROJECT` and `OWNER` ancestor (`fixed here`).
   - Updated `read_skill_evidence_lineage_sql` (`_skill_models.py`) to scan submissions & owner-verified `skill_variant_merges.merged_lineage_json` across the entire `collect_transitive_ancestors_sql` closure (`fixed here`).
   - Updated `SkillQueryMixin.list_skill_ancestors_in_db` (`skill_lineage_sources_for_ref`) to delegate to `collect_transitive_ancestors_sql`, extracted shared `_is_revision_blocked_in_policy` (`rev.status` in `{REVOKED, QUARANTINED, PENDING_APPROVAL, REJECTED}`, `policy.is_skill_revoked`, `policy.is_quarantined`, `policy.is_tombstoned`, CAS `blob_intact`), and added `SkillQueryMixin.has_blocked_skill_ancestors(ref)` checking `not chain or missing` and every ancestor `anc in chain[1:]` (covering both `OWNER`-scoped and `PROJECT`-scoped merge sources without falsely blocking `DORMANT` on `chain[0]`) (`fixed here`).
   - Application & proxies (`_skill_promotion_eval.py`, `tests/support/_sp4_runtime_proxies.py`): wired `has_restricted_skill_lineage` and `LiveRestrictions.has_restricted_record` to enforce `has_blocked_skill_ancestors(ref)` + ancestor `extra_lineage` checks, protecting `load_verified_promotion_resources`, `evaluate_default_switch_op`, `apply_default_switch_op`, `propose_variant_merge_op`, `approve_variant_merge_op`, `restore_dormant_variant_op`, `is_pinned_dormant_eligible`, `SkillPromotionService.promotion_queue`, `SkillService.skill_lineage_for_submission`, and `FixturePromotionStore.get_artifact`/`prepare_task` (`fixed here`).
   - Minor #1 (`_skill_promotion_operator.py`): added `_require_non_bool_int` rejecting `bool` across `manifest_from_payload` (`schema_version`) and `default_proposal_from_payload` (threshold and sample counts), plus `bool` type check on `require_non_inferior_success_rate` (`fixed here`).
   - Minor #2 (`_skill_models.py`): scoped `read_raw_promotion_telemetry_sql` `events` query via `d.owner_id = ? OR (d.owner_id IS NULL AND (u.owner_id = ? OR u.owner_id IS NULL))` and `_is_active_owner_explicit_ev` rejecting cross-owner, non-owner/inactive delivery scopes, and `dormant_at_record=True` explicit reads (`fixed here`).
   - Added `test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors` and killed mutants `M11` & `M12` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (lineage BFS and ancestor checks are read-only over committed `skill_revisions` and `'approved'` `skill_variant_merges` written inside single atomic transactions).
   2. Restore, rollback and migration rewind state: `holds` (policy revocations/quarantines/tombstones continue residing in `policy.db` and `has_blocked_skill_ancestors` re-evaluates them dynamically against `SkillStore` rows after any restore).
   3. Old binaries, old data, version fences: `holds` (queries existing `skill_revisions` and `skill_variant_merges` columns without modifying `v14`/`v11` schemas; missing merge rows on older unmerged data cleanly traverse `base_ref` only).
   4. Every path to the same invariant: `fixed here` (`evaluate_default_switch_op`, `apply_default_switch_op`, `restore_dormant_variant_op`, `is_pinned_dormant_eligible`, `propose_variant_merge_op`, `approve_variant_merge_op`, `promotion_queue`, and proxy serving gates all enforce `has_restricted_skill_lineage` -> `has_blocked_skill_ancestors` + `skill_lineage_sources` + `read_skill_evidence_lineage`).
   5. Concurrency, shutdown and cutoffs: `holds` (`seen: set[SkillRef]` terminates DAG traversal on diamond merges without infinite loops or false cycle errors).
   6. Authority, identity and scope: `fixed here` (`skill_variant_merges` lookup binds `owner_id`, `group_id`, `new_skill_id`, `new_variant_id`, and `merged_ref_digest`; cross-owner ancestor or evidence mismatch fails closed).
   7. Fail closed at limits and on the unknown: `fixed here` (missing revision ancestors or missing merge evidence anchors fail closed as restricted; `_require_non_bool_int` rejects booleans `True`/`False` in integer payload fields with `INVALID_INPUT`).
   8. What actually left, and to whom: `fixed here` (post-merge revocation/quarantine of any contributing `OWNER` or `PROJECT` source blocks all subsequent deliveries, restores, default switches, and pinned-dormant usage; `ignored_explicit` excludes dormant/non-owner events).
   9. The world outside the daemon: `holds` (no harness files touched; CAS `blob_intact` checks detect external CAS deletion/tampering on merge ancestors).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors` tests 2-level nested merge `M2 = merge(merge(oa, ob), oc)` against both `PROJECT` ancestor quarantine and `OWNER` source revocation across all 4 gates plus positive twins and Minor #1/#2 checks; mutants `M11` & `M12` killed in `1.31s` / `4.55s`).
   11. The document agrees with itself: `fixed here` (§1, §2.3, §3.2 `M11`/`M12`, §3.3, and this Fix Note match the exact symbols, counts, and receipts).

## 6. Stage-2 `#424` 3-Part 11-Lens Fix Notes (`@codex-reviewer`)

### Finding #1 (Lens 1, Lens 2, Lens 5: Store-first open grant reconciliation & post-commit dormancy visibility)
1. **Invariant:** Within the same restore epoch, recovery must classify a grant from durable store commit evidence before policy or signer checks and survive subsequent dormancy transitions.
2. **Sibling sweep:** Audited `reconcile_pending_promotions_op` (`_skill_promotion_batch.py`) and `SkillPromotionStoreMixin.is_promotion_grant_committed_in_store` (`_skill_queries.py`) across batch, `__variant_merge__`, and `__default_switch__` grants:
   - Moved `skills.is_promotion_grant_committed_in_store(grant)` immediately after restore-epoch parity (`grant.restore_epoch != live_epoch or grant.restore_epoch != policy_epoch` -> `'invalidated_by_restore'`), ahead of DR-lock, `trust_generation`, or `signer.revoked` checks (`fixed here`).
   - Updated `is_promotion_grant_committed_in_store` SQL for `__variant_merge__` and batch items from `r.status = 'active'` to `r.status NOT IN ('pending_approval', 'rejected')` so committed variants that later entered `'dormant'` or `'superseded'` remain durably recognized as `'committed'` (`fixed here`).
   - Checked sibling `__default_switch__` reconciliation (`_skill_queries.py`: queries `skill_default_proposals` status `'approved'`, unaffected by dormancy) and `SkillService.reconcile_pending_activations` (`_skills_activate.py`: checks `skill_activation_grants` independently — holds).
   - Verified via `test_sp4_4_stage2_codex_r1_fixes` + mutant `M13` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `fixed here` (grants orphaned after store commit always reconcile to `'committed'` within matching restore epoch).
   2. Restore, rollback and migration rewind state: `fixed here` (restore-epoch parity still classifies stale-epoch grants `'invalidated_by_restore'` first; matching-epoch committed grants never rewind to `'aborted'`).
   3. Old binaries, old data, version fences: `holds` (uses existing `skill_revisions`, `skill_variant_merges`, `skill_default_proposals`, and `skill_promotion_grants` columns).
   4. Every path to the same invariant: `fixed here` (batch, `__variant_merge__`, and `__default_switch__` follow identical epoch-then-store reconciliation order).
   5. Concurrency, shutdown and cutoffs: `fixed here` (post-commit signer revocation, `trust_generation` bump, DR lock, or dormancy sweep before restart reconciliation no longer falsifies grant outcome).
   6. Authority, identity and scope: `holds` (SQL binds `owner_id`, `approval_id`, and `proposal_digest`/`manifest_digest`; `scope = 'owner'` enforced).
   7. Fail closed at limits and on the unknown: `holds` (missing store tables, uncommitted rows, or mismatched `approval_id` still reconcile to `'aborted'`).
   8. What actually left, and to whom: `not applicable` (startup reconciliation classifies internal grant audit rows with no outbound payload changes).
   9. The world outside the daemon: `not applicable` (reconciler runs strictly against SQLite state with zero harness directory I/O).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` exercises batch + merge + default post-commit close failures under revocation + DR lock + dormancy; `M13` killed).
   11. The document agrees with itself: `fixed here` (§1, §3.2 `M13`, and this Fix Note match the exact lines and behavior).

### Finding #2 (Lens 1, Lens 4, Lens 6: Unique default-switch `proposal_id`s & non-clobber conflict detection)
1. **Invariant:** Each approved `skill_default_proposals` row must bind the exact signed proposal (`candidate_variant`, `candidate_ref`, `proposal_digest`, telemetry) and match the effect reported to the caller.
2. **Sibling sweep:** Audited `evaluate_default_switch_op` (`_skill_promotion_defaults.py`), `tx_upsert_default_proposal` (`_skill_queries.py`), and callers (`apply_default_switch_op`, `RuntimePromotionStore.set_owner_default`, `test_sp4_skill_promotion.py`):
   - Replaced static `f"def-{owner_id}-{group_id}-{candidate_variant}"` with a canonical SHA-256 digest tag over `(cur_ref, cand_ref, cand_closure, telemetry)` plus automatic collision suffix increment when an `'approved'` row already exists (`fixed here`).
   - Added explicit pre-upsert conflict check in `SkillPromotionStoreMixin.tx_upsert_default_proposal` raising `BrainError(REVISION_CONFLICT, "default_proposal_conflict")` whenever an existing row differs on owner/group/current/candidate/closure/`proposal_digest` or attempts to overwrite an `'approved'` `approval_id` (`fixed here`).
   - Checked sibling `tx_insert_variant_merge` (`_skill_models.py`: plain `INSERT` without `ON CONFLICT DO UPDATE` already rejects duplicate `proposal_id` — holds).
   - Verified `A -> B -> A -> B` switches + conflicting ID refusal in `test_sp4_4_stage2_codex_r1_fixes` + mutants `M14` & `M14b` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `fixed here` (`is_promotion_grant_committed_in_store` for `__default_switch__` relies on immutable `approval_id` + `proposal_digest` per row across `A -> B -> A` switches).
   2. Restore, rollback and migration rewind state: `holds` (restored `skill_default_proposals` rows remain intact and immutable against conflicting reuse).
   3. Old binaries, old data, version fences: `holds` (preserves 26-column `skill_default_proposals` table schema cleanly).
   4. Every path to the same invariant: `fixed here` (`evaluate_default_switch_op`, `apply_default_switch_op`, and `tx_upsert_default_proposal` all preserve immutability of committed rows).
   5. Concurrency, shutdown and cutoffs: `holds` (conflict check executes inside `store.transaction()` alongside head/epoch checks).
   6. Authority, identity and scope: `fixed here` (prevents signed proposal for candidate A from being paired with stale `candidate_ref` or overwrites under same `proposal_id`).
   7. Fail closed at limits and on the unknown: `fixed here` (colliding explicit or auto-generated `proposal_id` raises `REVISION_CONFLICT`).
   8. What actually left, and to whom: `holds` (live owner default pointer and persisted audit row remain mutually consistent).
   9. The world outside the daemon: `not applicable` (SQLite default proposal ledger writes only; no external filesystem I/O).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` verifies `A -> B -> A -> B`, original row preservation, and `default_proposal_conflict`; `M14` and `M14b` killed).
   11. The document agrees with itself: `fixed here` (Fix Note, §1 LOC, and §3.2 `M14`/`M14b` align).

### Finding #3 (Lens 4, Lens 6, Lens 7: Live `candidate_closure_digests` verification in `apply_default_switch_op`)
1. **Invariant:** The exact closure signed for a default switch must match the verified live candidate closure before consuming approval.
2. **Sibling sweep:** Audited batch (`_skill_promotion_batch.py:218`), merge (`_skill_promotion_variants.py:386-390`), and default switch (`_skill_promotion_defaults.py`):
   - Added explicit `live_prop.candidate_closure_digests != proposal.candidate_closure_digests` -> `REVISION_CONFLICT ("resource_closure_changed")` before `default_switch_evidence_drifted`, `live_prop.proposal_digest() != proposal.proposal_digest()` -> `REVISION_CONFLICT ("default_switch_proposal_mismatch")`, and `compute_skill_closure_digests(res_tuple) != proposal.candidate_closure_digests` -> `REVISION_CONFLICT ("resource_closure_changed")` after loading live CAS resources (`fixed here`).
   - Verified siblings: batch promotion compares `compute_skill_closure_digests(res_tuple) != item.closure_resource_digests`, and variant merge validates `compute_skill_closure_digests(merged_res) != expected_closure` (`holds`).
   - Verified tampered `candidate_closure_digests` rejection in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M15` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (closure validation runs prior to consuming nonce and opening `skill_promotion_grants`).
   2. Restore, rollback and migration rewind state: `holds` (restored CAS/revision closure mismatch fails before grant consumption).
   3. Old binaries, old data, version fences: `holds` (`ResourceDigest` list comparison uses existing `DefaultSwitchProposal` format).
   4. Every path to the same invariant: `fixed here` (batch, merge, and default switch all enforce live `compute_skill_closure_digests` parity).
   5. Concurrency, shutdown and cutoffs: `holds` (re-checks closure atomically under current store/CAS snapshot before opening grant).
   6. Authority, identity and scope: `fixed here` (prevents mismatched or tampered `candidate_closure_digests` from slipping under valid signature).
   7. Fail closed at limits and on the unknown: `fixed here` (both pre-load proposal closure drift and post-load CAS closure drift raise `REVISION_CONFLICT` before nonce consume).
   8. What actually left, and to whom: `not applicable` (pre-commit verification blocks invalid switch without modifying served outputs).
   9. The world outside the daemon: `not applicable` (operates solely over CAS and `SkillStore` rows).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` rejects signed proposal with tampered `candidate_closure_digests`; `M15` killed).
   11. The document agrees with itself: `fixed here` (§3.2 `M15` and Fix Note match implementation cleanly).

### Finding #4 (Lens 6, Lens 8, Lens 10: `SkillPromotionService.read_private_evidence` live principal `repo_grant` ACL)
1. **Invariant:** A private `Evidence` read requires a live grant/ACL for the authenticated `principal` on the `Evidence`'s source `repo_id`.
2. **Sibling sweep:** Audited `SkillPromotionService.read_private_evidence` (`skill_promotion.py`), `PolicySkillPromotionMixin.check_principal_repo_active` (`_policy_skill_promotion.py`), `SkillQueryMixin.read_private_evidence` (`_skill_queries.py`), and `RuntimePromotionStore.read_evidence` (`sp4_promotion_fixtures.py`):
   - Added `check_principal_repo_active` to `PromotionFullPolicyPort` and invoked `self._policy.check_principal_repo_active(principal_id=principal.principal_id, owner_id=principal.owner_id, repo_id=repo_id)` plus `self._policy.is_quarantined(dig)` check in `SkillPromotionService.read_private_evidence` (`fixed here`).
   - Verified `SkillStore.read_private_evidence` SQL (`_skill_models.py:433`: already binds `ep.owner_id = ? AND ep.repo_id = ?` — holds).
   - Tested direct `SkillPromotionService.read_private_evidence` calls for same-owner authorized (`repo_x`) vs unauthorized (`repo_y`) principals in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M16` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (read-only ACL query before reading CAS hold).
   2. Restore, rollback and migration rewind state: `holds` (queries live `repo_grant` and `repo_policy` tables in `policy.db` after any restore).
   3. Old binaries, old data, version fences: `holds` (uses existing `repo_grant`, `repo_policy`, and `principal` tables).
   4. Every path to the same invariant: `fixed here` (direct `SkillPromotionService.read_private_evidence` and `RuntimePromotionStore.read_evidence` both enforce principal repo grants).
   5. Concurrency, shutdown and cutoffs: `holds` (checks live policy DB state per read).
   6. Authority, identity and scope: `fixed here` (verifies `repo_policy.owner_id == principal.owner_id`, `principal.owner_id`, and active `repo_grant` row).
   7. Fail closed at limits and on the unknown: `fixed here` (missing grant or quarantined evidence digest fails closed with `UNAUTHENTICATED` / `QUARANTINED`).
   8. What actually left, and to whom: `fixed here` (private repo `X` CAS evidence bytes cannot be read by another principal of the same owner without a `repo_x` grant).
   9. The world outside the daemon: `not applicable` (reads internal held CAS blobs; zero external workspace files touched).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` tests direct `SkillPromotionService.read_private_evidence` ACL; `M16` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC and §3.2 `M16` match code and test receipts).

### Finding #5 (Lens 4, Lens 7, Lens 8: Enforce `Evidence` quarantine/tombstone checks even when `restrictions=None`)
1. **Invariant:** Every downstream promotion/default/dormant gate must enforce live quarantine/restriction checks on every transitive `skill` and `evidence` source.
2. **Sibling sweep:** Audited `has_restricted_skill_lineage` (`_skill_promotion_eval.py`), `SkillQueryMixin.has_blocked_skill_ancestors` (`_skill_queries.py`), and all callers (`load_verified_promotion_resources`, `SkillPromotionService.promotion_queue`, `evaluate_default_switch_op`, `apply_default_switch_op`, `propose_variant_merge_op`, `approve_variant_merge_op`, `restore_dormant_variant_op`, `is_pinned_dormant_eligible`, `render_pinned_dormant_artifact_ok`):
   - Updated `SkillQueryMixin.has_blocked_skill_ancestors` (`_skill_queries.py`) to also inspect `read_skill_evidence_lineage_sql(c, ref)` against `self._policy.is_quarantined(ev.source.digest)` and `self._policy.is_tombstoned("evidence"|"event", ev.source.id)` across all transitive ancestors (`fixed here`).
   - Added optional `policy: PromotionPolicyReadPort | None = None` to `has_restricted_skill_lineage` checking quarantine/revocation/tombstones on every `(*sources, *ev_sources, *extra_lineage)` entry even when `restrictions=None`, and passed `policy=policy` from every production caller (`fixed here`).
   - Verified `SkillPromotionService(..., restrictions=None)` rejects quarantined `Evidence` across `promotion_queue`, `has_restricted_skill_lineage`, and `has_blocked_skill_ancestors` in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M17` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (read-only transitive SQL + policy checks).
   2. Restore, rollback and migration rewind state: `holds` (dynamically re-reads `policy.is_quarantined` and `policy.is_tombstoned` on every call).
   3. Old binaries, old data, version fences: `holds` (inspects existing `skill_submission_outcomes` and `episode_evidence` lineage columns).
   4. Every path to the same invariant: `fixed here` (all 7 promotion/merge/default/dormant/nomination/queue callers pass `policy`, backed redundantly by `has_blocked_skill_ancestors`).
   5. Concurrency, shutdown and cutoffs: `holds` (bounded DAG traversal over transitive ancestors and evidence rows).
   6. Authority, identity and scope: `fixed here` (`read_skill_evidence_lineage_sql` verifies `(owner_id, repo_id, digest)` lineage bindings across ancestors).
   7. Fail closed at limits and on the unknown: `fixed here` (missing evidence anchors or quarantined/tombstoned evidence digests fail closed even with `restrictions=None`).
   8. What actually left, and to whom: `fixed here` (skills backed by quarantined `Evidence` cannot enter promotion queue, merge, default switch, restore, or pinned-dormant delivery).
   9. The world outside the daemon: `not applicable` (in-store policy/CAS enforcement; no external host artifacts read or written).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` verifies `restrictions=None` rejection on quarantined evidence; `M17` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC, §3.2 `M17`, and Fix Note match implemented code).

### Finding #6 (Lens 4, Lens 6: Reject private variant merges targeting reserved `"default"` variant ID)
1. **Invariant:** Approving a private variant merge must preserve the family's effective default.
2. **Sibling sweep:** Audited `propose_variant_merge_op`, `approve_variant_merge_op` (`_skill_promotion_variants.py`), and `read_owner_default_variant_sql` (`_skill_models.py`):
   - Added explicit `if new_variant_id == "default": raise BrainError(ErrorCode.INVALID_INPUT, "merge_target_variant_reserved_default")` in BOTH `propose_variant_merge_op` AND `approve_variant_merge_op` (against stored `row.new_variant_id`) so neither new merges nor pre-existing pending merge rows can create a `"default"` head bypassing §19 thresholds (`fixed here`).
   - Checked `tx_promote_batch_to_owner` (`_skill_ops.py`: explicitly honors `expected_owner_head_ref` and never routes around `skill_default_proposals` except valid canonical promotion — holds).
   - Verified both propose and approve rejection paths in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M18` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (validation executes before inserting or consuming merge rows/grants).
   2. Restore, rollback and migration rewind state: `fixed here` (guard in `approve_variant_merge_op` rejects even legacy/restored pending merge rows targeting `"default"`).
   3. Old binaries, old data, version fences: `holds` (legacy `skill_variant_merges` rows targeting `"default"` fail safely at approve time).
   4. Every path to the same invariant: `fixed here` (both `propose_variant_merge_op` and `approve_variant_merge_op` enforce the reserved `"default"` block).
   5. Concurrency, shutdown and cutoffs: `holds` (no lock changes; fast pre-transaction guard).
   6. Authority, identity and scope: `fixed here` (prevents bypassing §19 owner default ReadAck/diversity/rate gates via `"default"` variant merge).
   7. Fail closed at limits and on the unknown: `fixed here` (`"default"` target fails closed with `ErrorCode.INVALID_INPUT`).
   8. What actually left, and to whom: `fixed here` (unpinned repo default selection remains unchanged across private variant merges).
   9. The world outside the daemon: `not applicable` (application/DB gate on owner skill variant keys only).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` verifies both propose and approve refuse `"default"`; `M18` killed).
   11. The document agrees with itself: `fixed here` (§1 and §3.2 `M18` agree with this Fix Note).

### Finding #7 (Lens 2, Lens 4, Lens 5: Mandatory `policy` on `sweep_dormant_variants_op` & read-time `now_iso` dormancy refresh)
1. **Invariant:** Every dormant transition requires live policy DR-lock and restore-epoch parity, and the 90-day idle interval resets at the latest qualifying artifact read time.
2. **Sibling sweep:** Audited `sweep_dormant_variants_op`, `restore_dormant_variant_op` (`_skill_promotion_dormant.py`), `touch_active_owner_delivery_in_tx`, `touch_variant_activity_in_tx` (`_skill_ops.py`), and `tx_record_skill_get_result` (`_skill_queries.py`):
   - Made `policy: PromotionPolicyReadPort` mandatory (removed `= None` default) in `sweep_dormant_variants_op` and removed the `if policy is not None:` skip (`fixed here`).
   - Updated `touch_active_owner_delivery_in_tx` (`_skill_ops.py:594`) from `observed_at_iso=str(row[0])` (`d.delivered_at`) to `observed_at_iso=now_iso` (the qualifying `get_artifact` read timestamp) (`fixed here`).
   - Verified callers of `sweep_dormant_variants_op` (`SkillPromotionService.sweep_dormant_variants` already passes `self._policy` — holds) and `touch_variant_activity_in_tx` (`touch_active_owner_delivery_in_tx` is the sole caller — holds).
   - Verified mandatory `policy` arg (`TypeError`) + `+60d` read resetting idle window past `+100d` and expiring at `+150d` in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M19` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (`tx_record_skill_get_result` updates `skill_dormant_states` inside the same `store.transaction()` as `skill_get_results`).
   2. Restore, rollback and migration rewind state: `fixed here` (DR lock and restore-epoch parity can no longer be bypassed in `sweep_dormant_variants_op` by omitting `policy`).
   3. Old binaries, old data, version fences: `holds` (existing `skill_dormant_states.last_activity_at` column semantics preserved).
   4. Every path to the same invariant: `fixed here` (`sweep_dormant_variants_op` and `restore_dormant_variant_op` both require live `policy`; read-time activity uses `now_iso` in SQLite tx).
   5. Concurrency, shutdown and cutoffs: `fixed here` (monotonic `MAX(prev_iso, now_iso)` reset at artifact read time prevents premature dormancy cutoff at `< 90d` post-read).
   6. Authority, identity and scope: `holds` (only `status = 'ok'`, `read_mode = 'delivery'`, owner-scoped active deliveries refresh `last_activity_at`).
   7. Fail closed at limits and on the unknown: `fixed here` (missing `policy` fails at call boundary; expired `>= 90d` from latest read transitions cleanly to `'dormant'`).
   8. What actually left, and to whom: `holds` (keeps actively read variants non-dormant within 90 days of read while preserving pin-only dormancy isolation past 90d).
   9. The world outside the daemon: `not applicable` (in-DB dormancy state and timestamp calculation only).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` exercises `TypeError` without `policy` and `tx_record_skill_get_result` at `+60d` vs sweeps at `+100d`/`+150d`; `M19` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC and §3.2 `M19` align cleanly).

### Finding #8 (Lens 4, Lens 6, Lens 7: Fail-closed cryptographic verification on direct `SkillPromotionService` & verified operator boundary)
1. **Invariant:** Consuming a promotion approval requires cryptographic SSH verification or an explicit verified-operator boundary proof, never silent bypass when `ssh_verifier=None`.
2. **Sibling sweep:** Audited `SkillPromotionService`, `verify_approval_signature`, `verify_open_promotion_grant_before_commit` (`_skill_promotion_eval.py`), `commit_batch_promotion_op`, `approve_variant_merge_op`, `apply_default_switch_op`, `commit_operator_promotion_op` (`_skill_promotion_operator.py`), and `OperatorService` (`approvals.py`, `_approvals_actions.py`, `_approvals_types.py`):
   - Updated `verify_approval_signature` and `verify_open_promotion_grant_before_commit` so SSH channels reject `ssh_verifier is None` (`CAPABILITY_UNAVAILABLE`) or `signature is None` (`UNAUTHENTICATED`), and non-SSH channels reject `UNAUTHENTICATED` unless backed by a `VerifiedOperatorPromotionProof` matching `(approval.nonce, signer_id, channel)` (`fixed here`).
   - Added `OperatorService._verified_promotions` tracking nonces verified inside `OperatorService.verify_pending` (only after SSH or Passkey verification succeeds) and minting/consuming `VerifiedOperatorPromotionProof` strictly inside `_approvals_actions._commit_proposal_action` (`fixed here`).
   - Wired `SkillPromotionService.commit_operator_promotion` to forward both `self._ssh_verifier` and `verified_proof`, while keeping `SkillPromotionService.__init__(..., ssh_verifier=None)` optional solely for read-only/reconcile/dormant callers (`fixed here`).
   - Verified direct `commit_batch_promotion`, `approve_variant_merge`, `apply_default_switch`, `commit_batch_promotion_op` with `ssh_verifier=None`, `TERMINAL`/`PASSKEY_UV` direct bypass attempts, unverified `OperatorService.commit_call` skip, and end-to-end `OperatorService` approval in `test_sp4_4_stage2_codex_r1_fixes` + mutant `M20` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (`verify_approval_signature` runs both before opening `skill_promotion_grants` and again inside `verify_open_promotion_grant_before_commit`).
   2. Restore, rollback and migration rewind state: `fixed here` (`OperatorService.rebind_authorities` clears `_verified_promotions` across online policy restore).
   3. Old binaries, old data, version fences: `holds` (`SkillPromotionService.__init__` and `SkillPromotionOperatorPort` preserve optional defaults cleanly for existing wiring).
   4. Every path to the same invariant: `fixed here` (direct service methods, `*_op` helpers, and operator commit route all enforce `verify_approval_signature`).
   5. Concurrency, shutdown and cutoffs: `holds` (consumes proof key via `discard` upon dispatch in owner commit phase; no shared lock contention).
   6. Authority, identity and scope: `fixed here` (prevents forged/unsigned approvals or `TERMINAL`/`PASSKEY_UV` spoofing outside `OperatorService.verify_pending`).
   7. Fail closed at limits and on the unknown: `fixed here` (missing `ssh_verifier` raises `CAPABILITY_UNAVAILABLE`; missing signature or unverified operator call raises `UNAUTHENTICATED`).
   8. What actually left, and to whom: `not applicable` (inbound approval verification before opening owner promotion grants).
   9. The world outside the daemon: `holds` (cryptographic `ssh-keygen`/Ed25519 signature verification stays isolated off owner thread in `verify_pending` or direct verifier).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` tests all 3 direct commit methods, ops, `TERMINAL`, `PASSKEY_UV`, unverified `commit_call`, and full `OperatorService` approval; `M20` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC, §3.2 `M20`, and Fix Note match implemented code).

### Minor Note (Lens 4, Lens 7: Strict payload validation & explicit `target_scope` enforcement in `_skill_promotion_operator.py`)
1. **Invariant:** Untrusted operator promotion payloads must fail closed with `BrainError(INVALID_INPUT)` on missing/malformed fields or invalid `target_scope` rather than raising raw `KeyError` or silently overwriting `target_scope`.
2. **Sibling sweep:** Audited both `manifest_from_payload` and `default_proposal_from_payload` in `_skill_promotion_operator.py` (including `_parse_ref`, `_parse_resource_digests`, and `_require_non_bool_int`): added `_require_str` for every required string field (`source_repo_id`, `group_id`, `variant_id`, `proposal_id`, `candidate_variant`), switched raw key lookups to `.get(...)` validation, and rejected `"target_scope" in payload and payload.get("target_scope") != "owner"` with `INVALID_INPUT ("invalid_target_scope")`. Checked `test_sp4_4_stage2_codex_r1_fixes` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (payload parsing runs purely in memory before any DB/grant mutation).
   2. Restore, rollback and migration rewind state: `holds` (stateless parser independent of restore epoch).
   3. Old binaries, old data, version fences: `holds` (omitted `target_scope` remains `"owner"` while explicit invalid `target_scope` raises `INVALID_INPUT`).
   4. Every path to the same invariant: `fixed here` (`manifest_from_payload` and `default_proposal_from_payload` share `_require_str` and `_require_non_bool_int`).
   5. Concurrency, shutdown and cutoffs: `holds` (pure function with bounded validation cost).
   6. Authority, identity and scope: `fixed here` (prevents callers passing `"target_scope": "repo"` from being silently rewritten to `"owner"`).
   7. Fail closed at limits and on the unknown: `fixed here` (missing or empty/non-str keys raise `BrainError(INVALID_INPUT)` cleanly, never `KeyError`).
   8. What actually left, and to whom: `not applicable` (inbound payload parser before promotion/challenge evaluation).
   9. The world outside the daemon: `not applicable` (in-memory JSON dictionary validation only).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r1_fixes` exercises missing `source_repo_id`, missing item `group_id`, invalid `target_scope="repo"`, and minimal `default_proposal_from_payload`).
   11. The document agrees with itself: `fixed here` (§1 LOC and this Fix Note accurately reflect `_skill_promotion_operator.py`).

## 7. Stage-2 R2 `#451` 3-Part 11-Lens Fix Notes (`@codex-reviewer`)

### Finding #1 (Lens 4, Lens 6, Lens 7: Sealed canonical-message `VerifiedOperatorPromotionProof` & fail-closed rejection on forged proofs)
1. **Invariant:** Every promotion commit must bind successful cryptographic verification to the exact canonical approval message (`subject_id`, `action`, `owner_id`, `store_id`, `nonce`, and remaining message fields) and reject caller-forged proof objects across both direct and operator entrypoints.
2. **Sibling sweep:** Audited `VerifiedOperatorPromotionProof`, `verify_approval_signature`, `verify_open_promotion_grant_before_commit` (`_skill_promotion_eval.py`), `OperatorService` (`approvals.py`, `_approvals_actions.py`), `commit_operator_promotion_op` (`_skill_promotion_operator.py`), and direct service entrypoints (`SkillPromotionService` in `skill_promotion.py`, `commit_batch_promotion_op`, `approve_variant_merge_op`, `apply_default_switch_op`):
   - Made `VerifiedOperatorPromotionProof.__init__` raise `BrainError(UNAUTHENTICATED, "caller-forged operator proof")` (`_skill_promotion_eval.py`), restricted instantiation to `_mint_verified_operator_proof(...)` with private module sentinel `_OPERATOR_PROOF_SEAL`, and bound `_msg_bytes = approval.canonical_bytes()` (checking exact canonical message byte equality + `_seal` + `_signer_id` + `_channel` in `matches`) (`fixed here`).
   - Updated `verify_approval_signature` (`_skill_promotion_eval.py`) so any non-`None` `operator_proof` failing `isinstance(..., VerifiedOperatorPromotionProof)` or `matches(...)` raises `BrainError(UNAUTHENTICATED)` immediately without falling through, and added explicit type guard in `commit_operator_promotion_op` (`_skill_promotion_operator.py`) rejecting non-genuine `verified_proof` objects even when `ssh_verifier` is present (`fixed here`).
   - Updated `OperatorService._verified_promotions` (`approvals.py`) and `_approvals_actions._commit_proposal_action` to key verified promotion proofs on `(pending.message.canonical_bytes(), signer_id, pending.channel.value)` rather than `nonce` alone (`fixed here`).
   - Checked `SkillPromotionService.commit_batch_promotion`, `approve_variant_merge`, and `apply_default_switch`: none accept `verified_proof` or `operator_proof` parameters — direct service callers always require cryptographic `ssh_verifier` + `signature` (`holds`).
   - Verified in `test_sp4_4_stage2_codex_r2_fixes` + killed mutants `M21`, `M21b`, `M21c` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (proof validation runs before opening `skill_promotion_grants` and again in `verify_open_promotion_grant_before_commit`).
   2. Restore, rollback and migration rewind state: `holds` (`OperatorService.rebind_authorities` clears `_verified_promotions` on online restore; cryptographic binding stays in-memory per request).
   3. Old binaries, old data, version fences: `holds` (`ApprovalMessage.canonical_bytes()` already encodes `risk_policy_version` and `subject_revision` without schema changes).
   4. Every path to the same invariant: `fixed here` (all batch/merge/default direct calls, `commit_operator_promotion_op`, and `OperatorService.commit_call` reject forged proofs and same-nonce message substitutions).
   5. Concurrency, shutdown and cutoffs: `holds` (consumes `(canonical_bytes, signer_id, channel)` entry via `discard` on dispatch).
   6. Authority, identity and scope: `fixed here` (binds `store_id`, `owner_id`, `action`, `subject_id`, `subject_revision`, `resource_digests`, `nonce`, and signer/channel cryptographically).
   7. Fail closed at limits and on the unknown: `fixed here` (caller-constructed `VerifiedOperatorPromotionProof()`, duck-typed fake proofs, or substituted `ApprovalMessage` fields raise `ErrorCode.UNAUTHENTICATED`).
   8. What actually left, and to whom: `not applicable` (inbound approval proof verification before committing any owner promotion).
   9. The world outside the daemon: `holds` (preserves off-owner-thread `ssh-keygen` verification in `OperatorService.verify_pending`).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r2_fixes` exercises direct instantiation, fake object on both `svc_no_ssh` and verified `SkillPromotionService`, same-nonce `subject_id` substitution in `verify_approval_signature` and `OperatorService.commit_call`, plus positive twin; `M21`, `M21b`, `M21c` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC, §3.2 `M21`/`M21b`/`M21c`, and this Fix Note match code and tests).

### Finding #2 (Lens 1, Lens 4, Lens 5: Refuse status downgrade on `'approved'` `skill_default_proposals` rows)
1. **Invariant:** Once a `skill_default_proposals` row is `'approved'`, it must remain durable commit evidence and never be downgraded to `'pending_review'` or `'rejected'`.
2. **Sibling sweep:** Audited `SkillPromotionStoreMixin.tx_upsert_default_proposal` (`_skill_queries.py`), `apply_default_switch_op` (`_skill_promotion_defaults.py`), and sibling status transitions `tx_approve_variant_merge_status` (`_skill_queries.py:532`, guarded by `WHERE status = 'pending_review'` and `rowcount == 1` — holds) & `tx_promote_batch_to_owner` (`_skill_ops.py`: insert-only owner activation — holds):
   - Strengthened `tx_upsert_default_proposal` Python conflict guard (`_skill_queries.py`) to raise `BrainError(REVISION_CONFLICT, "default_proposal_conflict")` whenever `str(cur[14]) == "approved"` and either `rec.status != "approved"` or `approval_id` differs, closing same-`proposal_id` + same-`approval_id` downgrades (`fixed here`).
   - Hardened SQL `ON CONFLICT(proposal_id) DO UPDATE SET status = CASE WHEN skill_default_proposals.status = 'approved' THEN 'approved' ELSE excluded.status END` as SQL-level defense in depth (`fixed here`).
   - Verified `'pending_review'` and `'rejected'` downgrade attempts in `test_sp4_4_stage2_codex_r2_fixes` + killed mutant `M22` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `fixed here` (ensures durable `'approved'` evidence used by `is_promotion_grant_committed_in_store` for `__default_switch__` cannot be erased).
   2. Restore, rollback and migration rewind state: `holds` (restored `'approved'` rows retain protection across restart and crash recovery).
   3. Old binaries, old data, version fences: `holds` (SQL `CASE` guard uses standard SQLite syntax over existing `skill_default_proposals.status` column).
   4. Every path to the same invariant: `fixed here` (both pre-check Python guard and SQL `ON CONFLICT` clause enforce monotonic `'approved'` finality alongside `tx_approve_variant_merge_status`).
   5. Concurrency, shutdown and cutoffs: `fixed here` (prevents out-of-order/concurrent upsert with same `proposal_id` and `approval_id` from reverting committed `'approved'` status).
   6. Authority, identity and scope: `holds` (owner, group, candidate ref, closure, and `proposal_digest` checks remain enforced).
   7. Fail closed at limits and on the unknown: `fixed here` (any non-`'approved'` write over an `'approved'` row raises `BrainError(REVISION_CONFLICT)` inside the transaction).
   8. What actually left, and to whom: `not applicable` (internal default proposal state machine transition guard).
   9. The world outside the daemon: `not applicable` (pure SQLite transaction inside `brain.db`).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r2_fixes` tests both `'pending_review'` and `'rejected'` writes using identical `proposal_id` + `approval_id`; `M22` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC and §3.2 `M22` match `_skill_queries.py`).

### Minor Note (Lens 4, Lens 7: Strict `_require_str` validation for explicit `owner_id` & `store_id` in payload parsers)
1. **Invariant:** Explicit `owner_id` and `store_id` keys in operator promotion JSON payloads must pass strict non-empty `str` validation before ownership comparison rather than being coerced via `str(...)`.
2. **Sibling sweep:** Audited `manifest_from_payload` and `default_proposal_from_payload` in `_skill_promotion_operator.py`: replaced `str(payload.get("owner_id", owner_id))` in both functions and `str(payload.get("store_id", store_id))` in `manifest_from_payload` with `_require_str(payload, ...)` when key is present (rejecting `None`, `""`, or `int` with `ErrorCode.INVALID_INPUT` while preserving `IDENTITY_MISMATCH` on valid differing strings). Verified `test_sp4_4_stage2_codex_r2_fixes` and mutant `M23` (`fixed here`).
3. **Lens table:**
   1. Crash between two durable steps: `holds` (pure pre-mutation JSON validation).
   2. Restore, rollback and migration rewind state: `holds` (stateless input check).
   3. Old binaries, old data, version fences: `holds` (omitted `owner_id` / `store_id` defaults cleanly to authenticated context values).
   4. Every path to the same invariant: `fixed here` (`manifest_from_payload` and `default_proposal_from_payload` validate explicit identity keys uniformly with `_require_str`).
   5. Concurrency, shutdown and cutoffs: `holds` (constant-time local check).
   6. Authority, identity and scope: `fixed here` (prevents `None`/`int` type-coerced `owner_id` / `store_id` values from entering `CanonicalPromotionManifest` or `DefaultSwitchProposal`).
   7. Fail closed at limits and on the unknown: `fixed here` (empty or non-string `owner_id` / `store_id` raises `BrainError(INVALID_INPUT)`).
   8. What actually left, and to whom: `not applicable` (inbound payload parser before approval challenge/commit).
   9. The world outside the daemon: `not applicable` (in-memory dict parsing only).
   10. Evidence and oracles: `fixed here` (`test_sp4_4_stage2_codex_r2_fixes` verifies `None`, `""`, and `123` on `owner_id` and `store_id`; `M23` killed).
   11. The document agrees with itself: `fixed here` (§1 LOC and §3.2 `M23` agree cleanly).
