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
| Application | `src/superbrain/application/skill_promotion.py` | 579 | `SkillPromotionService` & `SkillPromotionDeliveryMixin` facade |
| Application | `src/superbrain/application/_skill_promotion_batch.py` | 367 | Single-tx batch promotion, crashpoints, `reconcile_pending_promotions_op` |
| Application | `src/superbrain/application/_skill_promotion_eval.py` | 462 | Closure integrity, quarantine/revocation/lineage checks, `ReadAck` aggregation & rate counting |
| Application | `src/superbrain/application/_skill_promotion_variants.py` | 516 | Private variant merge proposal/approval & closure verification |
| Application | `src/superbrain/application/_skill_promotion_defaults.py` | 301 | Owner default switch evaluation & approval commit |
| Application | `src/superbrain/application/_skill_promotion_dormant.py` | 133 | `90d` idle dormant sweep & owner recovery without pin mutation |
| Application | `src/superbrain/application/_skill_promotion_operator.py` | 496 | Operator challenge preparation, commit dispatch, pinned-dormant warning helpers |
| Application | `src/superbrain/application/skills.py` | 586 | Parallel repo `X`/`Y` skill fork & revision effect preparation |
| Application | `src/superbrain/application/approvals.py` | 526 | `OperatorService` integration for `skill_promote.*` actions |
| Application | `src/superbrain/application/_approvals_actions.py` | 305 | `skill_promote` prepare & commit dispatch routing |
| Application | `src/superbrain/application/_approvals_types.py` | 555 | `SkillPromotionOperatorPort` & HIGH-risk challenge builders |
| Application | `src/superbrain/application/review_apply.py` | 493 | Q25 pre-approval `INVALID_INPUT` (`skill_sync`/`skill*`) & `UNSAFE_PATH` harness skill dir checks |
| Composition | `src/superbrain/composition/operator_entry.py` | 284 | Operator promotion action wiring |
| Storage | `src/superbrain/storage/_policy_skill_promotion.py` | 406 | `PolicySkillPromotionMixin` (`skill_promotion_grants` + `skill_promotion_grant_items` open/end/read + `live_restore_epoch`) |
| Storage | `src/superbrain/storage/_policy_skills.py` | 545 | `PolicySkillMixin` composing promotion grant & signer/quarantine/revocation gates |
| Storage | `src/superbrain/storage/skills.py` | 597 | `SkillStore` batch/merge/default/dormant persistence APIs |
| Storage | `src/superbrain/storage/_skill_models.py` | 577 | SQL helpers for scope heads, private `Evidence` ACL (`(owner_id, repo_id)`), merge/default/telemetry queries |
| Storage | `src/superbrain/storage/_skill_ops.py` | 597 | Single-tx batch promotion, default switch, dormancy transitions & conflict guards |
| Storage | `src/superbrain/storage/_skill_queries.py` | 587 | Closure digest verification, candidate/search filtering & pin-loss checks |
| Tests/Support | `tests/support/_sp4_runtime_proxies.py`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py` | — | Live `SkillStore` + `PolicyStore` proxies & `551` integration tests (`runtime` scope) |

All `src/**/*.py` files were verified `<= 600` LOC (`OVER600: []`, max `597` LOC).

## 2. Core Guarantees Implemented & Verified

1. **Single-Tx Atomic Batch Promotion (`X` -> `owner`) & Evidence Privacy Isolation:**
   - `CanonicalPromotionManifest` binds every `SkillRef`, `group_id`, `variant_id`, `closure_resource_digests`, and `expected_owner_head_ref` under `ApprovalAction.SKILL_PROMOTE` (`HIGH`).
   - `consume_approval_and_open_skill_promotion_grant` verifies signer, nonce, `trust_generation`, live `restore_epoch`, and DR lock before opening a `skill_promotion_grants` (`status='open'`) + `skill_promotion_grant_items` intent.
   - `_skill_promotion_batch.py` checks `cur_grant.status == "open"`, `restore_epoch`, `trust_generation`, DR lock, re-verifies signature, runs crashpoint `skill.activate.after_policy_before_head_commit`, promotes the entire batch in one `SkillStore` transaction (keeping source `Evidence` `repo`-private in `read_private_evidence_sql` and preserving repo `X` `skill_pins`), runs crashpoint `skill.activate.after_head_commit_before_grant_end`, and closes the grant (`status='committed'`).
   - Any drift across any item (head change, epoch bump, closure tamper, revoked signer, quarantined digest, restricted lineage, policy flag disabled, §8.7 project content violation) aborts the whole batch so zero owner heads or repo scopes change. Open grants invalidated by `restore_policy` (`status='invalidated_by_restore'`) reject transition to `'committed'` (`ErrorCode.REVISION_CONFLICT`).
2. **Pre-Approval Q25 Guard (`review_apply.py`):**
   - `ReviewApplyService.create_proposal` rejects `kind` targeting `skill_sync` / `skill_promote` / `skill_activate` with `ErrorCode.INVALID_INPUT` and harness skill directories (`skill_sync/...`, `.claude/skills/...`, `.codex/skills/...`) with `ErrorCode.UNSAFE_PATH` before approval or file staging.
3. **Private Variant Merges (`skill_variant_merges`):**
   - `propose_variant_merge_op` records `diff_vs_a`, `diff_vs_b`, `merged_lineage_json`, `closure_resource_digests_json`, and `proposal_digest` with zero modification to existing heads, pins, or owner default. `approve_variant_merge_op` re-checks lineage, closures, quarantine/revocation, owner §8.7 gate, and signer before creating the merged owner variant while keeping existing pins and default intact.
4. **Locked §19 Owner Default Switch (`skill_default_proposals`) & `90d` Dormant State Machine (`skill_dormant_states`):**
   - `summarize_default_metrics` counts only verified MCP `ReadAck`s on active owner deliveries (`valid_read_ack_count >= 5`), explicitly excluding `ServedReceipt`-only events, `local_file`, and `mcp_explicit` reads; requires `distinct_repos >= 2` or `distinct_tasks >= 3`; and enforces exact integer cross-multiplication `candidate_succeeded * default_total >= default_succeeded * candidate_total`. Approval never shifts `skill_pins`.
   - `sweep_dormant_variants_op` marks active owner variants `'dormant'` strictly at `(now - last_activity_at) >= timedelta(days=90)` (`89d` stays `'active'`). Pinned repos keep working with `pinned_variant_dormant` warnings while unpinned reads/deliveries omit dormant variants; `restore_dormant_variant_op` recovers to `'active'` (`recovered_at`, `recovered_by`) after checking revocation, quarantine, and lineage.

## 3. TDD & Behavioral Verification Receipts

### 3.1 Original RED -> GREEN Progression
- **Original fixture RED:** `tests/integration/test_sp4_skill_promotion.py:223` (`assert SP4_PROMOTION_SCOPE == "runtime"`) failed `AssertionError: assert 'fixture' == 'runtime'` on baseline fixture wiring prior to runtime migration.
- **Runtime migration intermediate REDs resolved cleanly:**
  - Full live conversion run (`task-1595`): `531 passed, 15 failed` across `test_sp4_skill_promotion.py`, all fixed and verified across targeted clusters (`43 passed in 73.70s`, `task-1734`).
  - Newly added SP4-4 end-to-end runtime anchor extension run (`task-1813` -> `task-1875` -> `task-1902`): Case 83 identical default `remote` on `chk_x`/`chk_y`, Case 84 `skill_draft` wire keys (`variant_of`), Case KB closure digest (`compute_skill_closure_digest`), and `restore_policy(..., migrations=KERNEL_POLICY_MIGRATIONS)` resolved to **`5 passed, 546 deselected in 9.82s`**.

### 3.2 Isolated Single-Fault Behavioral Mutations (`tests/integration/test_sp4_skill_promotion.py`)
Executed via isolated temporary single-fault mutations with SHA-256 byte-for-byte restoration (`task-1947`):

| ID | Fault Injected (1 fault per run) | Target Filter | Result | Observed Failure Summary |
|---|---|---|---|---|
| `M1` | `_skill_promotion_batch.py`: skip `_validate_batch_preconditions` resource/quarantine checks for `idx > 0` | `test_sp4_4_atomic_batch_reject_on_drift_and_quarantine` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:7598` (`1 failed, 550 deselected in 0.91s`) |
| `M2` | `_skill_promotion_eval.py`: add `ignored_served + ignored_local` into `valid_read_ack_count` | `test_sp4_4_variant_merge_default_threshold_and_dormant` | **KILLED (`rc=1`)** | `AssertionError: assert (not True)` at `:7710` (`valid_read_ack_count=14` accepted, `1 failed`) |
| `M3` | `_promotion_thresholds.py`: off-by-one `valid_read_ack_count < config.min_read_acks - 1` | `test_default_switch_threshold_boundary_read_ack_only` | **KILLED (`rc=1`)** | `2 failed, 4 passed, 545 deselected in 10.85s` (`offset=-1` wrongly `eligible=True`) |
| `M4` | `_promotion_thresholds.py`: off-by-one `timedelta(days=config.idle_days - 1)` | `test_dormant_idle_threshold_and_restore_without_shifting_pins` | **KILLED (`rc=1`)** | `2 failed, 4 passed, 545 deselected in 4.14s` (`89d`/`29d` marked dormant at `:1934`) |
| `M5` | `_promotion_thresholds.py`: `is_success_rate_non_inferior` always returns `True` | `test_sp4_4_crash_recovery_policy_restore_reopen_and_kernel_bridge_outcomes` | **KILLED (`rc=1`)** | `AssertionError: assert (not True)` at `:8118` (`0.6 < 1.0` wrongly `eligible=True`) |
| `M6` | `_skill_models.py`: drop `AND ep.repo_id = ?` in `read_private_evidence_sql` | `test_sp4_4_batch_promotion_and_evidence_isolation` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:7503` (repo `Y` read repo `X` private evidence) |
| `M7` | `review_apply.py`: bypass `_check_q25` harness skill dir & internal target guard | `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` | **KILLED (`rc=1`)** | `Failed: DID NOT RAISE BrainError` at `:1442` (`1 failed, 550 deselected in 0.65s`) |
| `M8` | `_skill_promotion_eval.py`: skip `if meta.digest and policy.is_quarantined(meta.digest):` check | `test_sp4_4_atomic_batch_reject_on_drift_and_quarantine` | *Defense-in-depth note* (`rc=0`) | Storage CAS `read_held_blob` in `SkillStore` independently blocks quarantined blob reads (`verify_revision_closure_intact` rejects even if precheck skipped) |

### 3.3 Post-Final-Edit Static & Dual-Python Verification Matrix
All checks below ran after the final `.py` code/test edit:

| Gate | Environment / Invocation | Outcome |
|---|---|---|
| File LOC Cap (`<= 600`) | `src/**/*.py` line count check | `OVER600: []` (max `597`) |
| Lint | `uv run ruff check src tests scripts` | `All checks passed!` |
| Strict Typing | `uv run mypy --strict src tests scripts` | `Success: no issues found in 651 source files` |
| Architecture Boundaries | `uv run lint-imports` | `Analyzed 348 files, 2430 dependencies` · `Contracts: 2 kept, 0 broken` |
| 10-Suite Matrix (Py `3.14.3`) | `uv run pytest` (`test_imports.py`, `test_t9_ci_seal.py`, `test_sp3_skill_contract.py`, `test_sp3_skill_restore.py`, `test_sp4_review_admission.py`, `test_review_apply_cli_and_operator.py`, `test_sp3_skill_submission.py`, `test_sp3_skill_delivery.py`, `test_sp3_skill_usage.py`, `test_sp4_skill_promotion.py`) | **`636 passed, 1 skipped in 852.32s`** (`task-1962`) |
| 10-Suite Matrix (Py `3.11.9`) | `venv311` (`PYTHONPYCACHEPREFIX` isolated, `cpython-311` `.pyc` cleared, `PYTHONPATH=<ws>\src;<ws>`) same 10 files | **`636 passed, 1 skipped in 953.26s`** (`task-1976`; sole skip: `tests/storage/test_sp3_skill_restore.py:3004: OS symlink creation unavailable in non-CI host: OSError`) |

*(Note: `test_sp4_skill_promotion.py` accounts for all `551` runtime SP4-4 tests within the `636`-passed total; `test_sp3_skill_restore.py:3004` is the sole host OS symlink skip on Windows non-CI hosts.)*

## 4. 11-Lens Self-Audit Table

| # | Lens | Status | Concrete SP4-4 Check / Justification |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | `consume_approval_and_open_skill_promotion_grant` writes an `'open'` `skill_promotion_grants` + `skill_promotion_grant_items` intent before `SkillStore` commit; crashpoints `skill.activate.after_policy_before_head_commit` and `after_head_commit_before_grant_end` + `reconcile_pending_promotions_op` converge deterministically on reopen (`0` partial commits or duplicate grants). |
| 2 | Restore, rollback and migration rewind state | `holds` | Policy grants carry `restore_epoch` + `trust_generation`; `restore_policy` marks open grants `'invalidated_by_restore'` (SP4-1 hook `_policy_skill_review_restore.py` preserved untouched), `end_skill_promotion_grant` & `_skill_promotion_batch.py` refuse `'invalidated_by_restore'` transitions (`REVISION_CONFLICT`), and `PolicyStore` restores fail closed against stale approval epochs. |
| 3 | Old binaries, old data, version fences | `holds` | Uses existing SP4-1 locked schema (`SkillStore v14`, `PolicyStore v11`, `SP4_4_SHARED_TABLES`) with zero migration edits; `PROMOTION_MANIFEST_SCHEMA_VERSION = 1` and `RISK_POLICY_VERSION` checks fail closed (`UNSUPPORTED_VERSION`) on mismatched payload versions. |
| 4 | Every path to the same invariant | `holds` | Quarantine, revocation, restricted evidence lineage (`_skill_promotion_eval.py`, `_skill_queries.py`), and Q25 harness skill path checks (`review_apply.py` + `core/proposals.py`) execute identically across batch promotion, variant merge, default switch, `OperatorService`, `get_artifact`, `prepare_task`, `search_knowledge`, `promotion_queue`, and `restore_dormant_variant`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single writer lease fencing (`live_restore_epoch`, SQLite transactions, optimistic `expected_owner_head_ref` & `expected_base_head_ref` checks) prevents concurrent race commits; `_md_commonmark.py` + `_md_path_scan.py` enforce linear `O(N)` bounds on §8.7 HTML/Markdown scans. |
| 6 | Authority, identity and scope | `holds` | Caller identity is bound to server-verified `Principal` (`CLI_HARNESS_ID` required for owner actions; repo `X`/`Y` ownership checked against `policy.repo_policy_flags`); `Evidence` lookups enforce `(owner_id, repo_id)` ACL in SQL; approvals bind full sorted `SkillRef` + closure `ResourceDigest` tuples. |
| 7 | Fail closed at limits and on the unknown | `holds` | Unknown/restricted lineage raises `QUARANTINED`, malformed JSON/depths/duplicate keys/bad threshold ints (`bool` or `< 1`) raise `INVALID_INPUT`, missing policy/DR lock raises `POLICY_UNAVAILABLE`, and HTML wrapper depth caps (`_MAX_WRAPPER_PASSES`) fail closed. |
| 8 | What actually left, and to whom | `holds` | Repo `X` -> `owner` promotion keeps `Evidence` repo-scoped (never readable by repo `Y`), §8.7 gate blocks workspace identifiers/absolute paths on owner promotion/merge/default switch, and dormant/revoked/quarantined artifacts redact on reads. |
| 9 | The world outside the daemon | `holds` | Pre-approval Q25 (`review_apply.py` + `core/proposals.py`) rejects any `ChangeProposal` targeting `.claude/skills`, `.codex/skills`, `skill_sync`, or internal store dirs (`UNSAFE_PATH` / `INVALID_INPUT`), ensuring zero outside writes into harness skill directories (`Case 92` checked on disk). |
| 10 | Evidence and oracles | `holds` | Verified via `551` live-runtime SP4-4 tests (including positive + negative twins for ReadAck vs `ServedReceipt`-only/`local_file`/`mcp_explicit`, `4` vs `5` ReadAcks, `89d` vs `90d` dormancy, `<= 600` LOC), `7/7` killed isolated fault mutants `M1..M7`, and `636 passed, 1 skipped` parity across Python `3.14.3` and `3.11.9`. |
| 11 | The document agrees with itself | `fixed here` | File inventory, exact LOC, test counts, mutant IDs (`M1..M7` killed, `M8` CAS note), and cross-reference in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` match the observed repository state verbatim. |
