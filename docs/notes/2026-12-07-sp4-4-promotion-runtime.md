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
| Application | `src/superbrain/application/skill_promotion.py` | 584 | `SkillPromotionService` & `SkillPromotionDeliveryMixin` facade |
| Application | `src/superbrain/application/_skill_promotion_batch.py` | 354 | Single-tx batch promotion, crashpoints, `reconcile_pending_promotions_op` |
| Application | `src/superbrain/application/_skill_promotion_eval.py` | 522 | Closure integrity, shared grant-commit guards, quarantine/revocation/lineage checks, `ReadAck` aggregation & rate counting |
| Application | `src/superbrain/application/_skill_promotion_variants.py` | 533 | Private variant merge proposal/approval & closure verification |
| Application | `src/superbrain/application/_skill_promotion_defaults.py` | 322 | Owner default switch evaluation & approval commit |
| Application | `src/superbrain/application/_skill_promotion_dormant.py` | 145 | `90d` idle dormant sweep & owner recovery with DR-lock/epoch guards and without pin mutation |
| Application | `src/superbrain/application/_skill_promotion_operator.py` | 512 | Operator challenge preparation, commit dispatch, strict int validation, pinned-dormant warning helpers |
| Application | `src/superbrain/application/skills.py` | 586 | Parallel repo `X`/`Y` skill fork & revision effect preparation |
| Application | `src/superbrain/application/approvals.py` | 526 | `OperatorService` integration for `skill_promote.*` actions |
| Application | `src/superbrain/application/_approvals_actions.py` | 305 | `skill_promote` prepare & commit dispatch routing |
| Application | `src/superbrain/application/_approvals_types.py` | 555 | `SkillPromotionOperatorPort` & HIGH-risk challenge builders |
| Application | `src/superbrain/application/review_apply.py` | 493 | Q25 pre-approval `INVALID_INPUT` (`skill_sync`/`skill*`) & `UNSAFE_PATH` harness skill dir checks |
| Composition | `src/superbrain/composition/operator_entry.py` | 284 | Operator promotion action wiring |
| Storage | `src/superbrain/storage/_policy_skill_promotion.py` | 406 | `PolicySkillPromotionMixin` (`skill_promotion_grants` + `skill_promotion_grant_items` open/end/read + `live_restore_epoch`) |
| Storage | `src/superbrain/storage/_policy_skills.py` | 545 | `PolicySkillMixin` composing promotion grant & signer/quarantine/revocation gates |
| Storage | `src/superbrain/storage/skills.py` | 597 | `SkillStore` batch/merge/default/dormant persistence APIs |
| Storage | `src/superbrain/storage/_skill_models.py` | 598 | SQL helpers for scope heads, private `Evidence` ACL (`(owner_id, repo_id)`), BFS merge/base lineage, telemetry queries |
| Storage | `src/superbrain/storage/_skill_ops.py` | 597 | Single-tx batch promotion, default switch, dormancy transitions & conflict guards |
| Storage | `src/superbrain/storage/_skill_queries.py` | 586 | Closure digest verification, ancestor revocation/quarantine checks, grant commit verification, search/pin-loss checks |
| Tests/Support | `tests/support/_sp4_runtime_proxies.py`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py` | — | Live `SkillStore` + `PolicyStore` proxies & `554` integration tests (`runtime` scope) |

All `src/**/*.py` files were verified `<= 600` LOC (`OVER600: []`, max `598` LOC).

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

### 3.3 Post-Final-Edit Static & Dual-Python Verification Matrix
All checks below ran after the final `.py` code/test edit (`task-2267`):

| Gate | Environment / Invocation | Outcome |
|---|---|---|
| File LOC Cap (`<= 600`) | `src/**/*.py` line count check | `OVER600: []` (max `598`) |
| Lint | `uv run ruff check src tests scripts` | `All checks passed!` |
| Strict Typing | `uv run mypy --strict src tests scripts` | `Success: no issues found in 651 source files` |
| Architecture Boundaries | `uv run lint-imports` | `Analyzed 348 files, 2432 dependencies` · `Contracts: 2 kept, 0 broken` |
| 10-Suite Matrix (Py `3.14.3`) | `uv run pytest` (`test_imports.py`, `test_t9_ci_seal.py`, `test_sp3_skill_contract.py`, `test_sp3_skill_restore.py`, `test_sp4_review_admission.py`, `test_review_apply_cli_and_operator.py`, `test_sp3_skill_submission.py`, `test_sp3_skill_delivery.py`, `test_sp3_skill_usage.py`, `test_sp4_skill_promotion.py`) | **`639 passed, 1 skipped in 855.98s`** (`task-2267`) |
| 10-Suite Matrix (Py `3.11.9`) | `venv311` (`PYTHONPYCACHEPREFIX` isolated, `cpython-311` `.pyc` cleared, `PYTHONPATH=<ws>\src;<ws>`) same 10 files | **`639 passed, 1 skipped in 844.64s`** (`task-2267`; sole skip: `tests/storage/test_sp3_skill_restore.py:3004: OS symlink creation unavailable in non-CI host: OSError`) |

*(Note: `test_sp4_skill_promotion.py` accounts for all `554` runtime SP4-4 tests within the `639`-passed total; `test_sp3_skill_restore.py:3004` is the sole host OS symlink skip on Windows non-CI hosts.)*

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
| 10 | Evidence and oracles | `holds` | Verified via `554` live-runtime SP4-4 tests (including positive + negative twins for ReadAck vs `ServedReceipt`-only/`local_file`/`mcp_explicit`, `4` vs `5` ReadAcks, `89d` vs `90d` dormancy, post-commit close faults, DR lock/epoch split, nested merge revocations, `<= 600` LOC), `12/12` killed isolated fault mutants, and `639 passed, 1 skipped` parity across Python `3.14.3` and `3.11.9`. |
| 11 | The document agrees with itself | `fixed here` | File inventory, exact LOC, test counts, mutant IDs (`M1..M7`, `M9a`, `M9b`, `M10..M12` killed, `M8` CAS note), Stage-1 `#404` 3-part Fix Notes, and cross-reference in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` match the observed repository state verbatim. |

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
