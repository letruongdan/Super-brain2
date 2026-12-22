# SP4-6 · Full Windows Acceptance Gate, 29-File Seal Audit & SP5/SP6 Handover Dossier

**Date:** 2026-12-10  
**Worktree / Branch:** `swarm-sp4-acceptance-owner-25bd2778`  
**Base (`B3`):** `2f2d0f02ae63af7660102811ee79f1b34bd164bc`  
**Verified `CODE_SHA` (`src/`):** `70dbf90c491555eeb9f9b13bebc24d055d421e95` (`git diff 70dbf90..HEAD -- src/` is empty)  
**Host OS:** `win32` (`Windows-11-10.0.26300-SP0`)  
**Interpreters Tested:** Python `3.14.3` (`.venv`) and Python `3.11.9` (locked isolated venv via `uv sync --locked --offline --python 3.11`)  
**M2 Claim Scope:** *Committed M2 receipts prove only the specific observed runs recorded therein on Windows (`win32`); they do not establish general skill utility or broader cross-OS/cross-model generalization.*

---

## 1. Commit SHA Chain & Artifact Digest Ledger

| Milestone | Commit / Artifact | Exact SHA / Digest | Notes |
|---|---|---|---|
| **SP3 Final Baseline** | `4f39930` | `4f399307e099ecd7906bb7bfc094c5c22052c22b` | Upstream SP3-6 sealed baseline |
| **SP4 Phase 0 (`B0`)** | `B0` (`chore(graphify)`) | `3581ba0977014ce9b0033a203235bbb2ac44666f` | SP3-6 + SP4-0 O9 + SP4-2/SP4-4 fixture packs |
| **SP4 Phase 1 (`B1`)** | `B1` (`sp4(phase1)`) | `a05642be2841c967ec996103fa575c1e0a352660` | SP4-1 admission, slots, quota, `brain.db v14` / `policy.db v11` |
| **SP4 Phase 2 (`B2`)** | `B2` (`sp4(phase2)`) | `6d79a59116ba85cf1533a7757e1fd466f7c4fc3d` | Track A (SP4-2/3 review runtime + `I2-OS-01`) + Track B (SP4-4 promotion runtime) |
| **SP4 Phase 3 `CODE_SHA`** | `70dbf90` | `70dbf90c491555eeb9f9b13bebc24d055d421e95` | `DaemonReviewWorker`, `VerifiedOperatorPromotionProof` seal, O9 `command_argv_matcher` |
| **SP4 Phase 3 (`B3`)** | `B3` (`sp4(phase3)`) | `2f2d0f02ae63af7660102811ee79f1b34bd164bc` | Phase 3 M2 R2 receipts/report + `graphify-out/` |
| **Wire Contract** | [`schemas/mcp-tools-v2.json`](../../schemas/mcp-tools-v2.json) | `sha256:109906c1da27b9a35af6bd4a7ae374c83e769e81d30674d7baadcbe267db0b46` | Frozen / unchanged throughout SP4 |
| **Dependency Lockfile** | [`uv.lock`](../../uv.lock) | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` | Locked dependencies verified under `--locked` |
| **O9 Build Digest (`src/`)** | `rcpt-sp4-o9-claude-openrouter-51964c10` | `sha256:426a392c30891b3d65040be31cf98749cfe5218ba0b43ed50a763f657617fa12` | Preserved unchanged (`0` `src/` edits in Phase 4) |
| **Task9 Seal (Pre-Reseal)** | [`.verification/task9-seal.json`](../../.verification/task9-seal.json) | `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3` | Untouched in Step 1 pending Stage-1/Stage-2 reseal authorization |

### O9 & M2 Receipts Index

| Receipt File | Receipt ID / Kind | Verdict / Passed | File SHA-256 | Embedded Digest / Build Digest |
|---|---|---|---|---|
| [`claude-code-openrouter-o9-receipt.json`](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) | `rcpt-sp4-o9-claude-openrouter-51964c10` (`native`) | `7/7` probes passed (`claude-code` `2.1.337`) | `sha256:dac74415950f4dafe57d29c972a276024e33c0c0d1b5ed9590d304c5e6ea5d07` | `receipt_digest`: `sha256:dc7d4e5ee5b1950586c566d7ec22a0fbbe5c93cd92e3c76163b12ea485be88dc`<br>`build_digest`: `sha256:426a392c30891b3d65040be31cf98749cfe5218ba0b43ed50a763f657617fa12` |
| [`codex-cli-o9-receipt.json`](sp4-0-receipts/codex-cli-o9-receipt.json) | `rcpt-sp4-o9-codex-cli-b5baaa86` (`native`) | `3/7` passed, **`unsupported`** (`codex` `0.174.0`, `shell_tool_executed`) | `sha256:6d99bd8a3aad0de01d70c5ad046833b80cba77e62ce9165d21455ae2187c74ff` | `receipt_digest`: `sha256:e84e06dd8bcc99dc4e8683adaf03139028898fd556f93a85a28da96a13b537fe`<br>`build_digest`: `sha256:27f24ef48a2c8230fd40912e619bf5d4c017816d1ab4772ad5cebb6930b0bfc9` |
| [`fixture-o9-receipt.json`](sp4-0-receipts/fixture-o9-receipt.json) | `rcpt-sp4-o9-fixture-5810239f` (`fixture`) | `7/7` probes passed (`GuardedReviewRunner` refuses) | `sha256:38e34c86a070dd5572969750d71101ef3abd2206c449c911e6a62b6036643f4e` | `receipt_digest`: `sha256:8c8bd5b61c3fe6cddb47fcdf74637ce7b7e2bd0e8cbcdc4490e5be1219f7d076`<br>`build_digest`: `sha256:426a392c30891b3d65040be31cf98749cfe5218ba0b43ed50a763f657617fa12` |
| [`native-m2-receipt.json`](sp4-5-m2-receipts/native-m2-receipt.json) | `receipt_kind="native"` (`CODE_SHA=70dbf90`) | `passed: true` (Criteria 1–5; `succeeded_no_candidate`) | `sha256:8afd480a49fe9d9154444284c9b06b7f603229af6687d17142bcd76ac31d2af8` | Untouched in Phase 4 (`src/` parity preserved) |
| [`fixture-m2-receipt.json`](sp4-5-m2-receipts/fixture-m2-receipt.json) | `receipt_kind="fixture"` (`B3=2f2d0f0`) | `passed: true` (Criteria 1–5 + `pending_or_cancelled_reason`) | `sha256:251152fb2a0c16b90f15f02d7c53adc523d30e689ff59f4a5b20b982dcc3b30b` | Regenerated after Phase-3 minor fix (`cancelled_window_reason` -> `pending_or_cancelled_reason`) |

---

## 2. Phase-3 Deferred Minor Remediations (`#503` / `#504`)

1. **Report Count & Key Parity (`docs/notes/2026-12-09-sp4-5-m2-native-report.md`):**
   - Fixed the `599` -> `590` count typo on lines 100–101, 117, and 119 for the 6-file SP4 suite (`9 + 4 + 4 + 5 + 11 + 557 = 590`), and updated `cancelled_window_reason` -> `pending_or_cancelled_reason` and regenerated `fixture-m2-receipt.json` IDs in Section 3.
2. **Sanitization & Mid-Task Kill Guard (`scripts/_m2_helpers.py`):**
   - Extended `_SECRET_PATTERNS` so `Bearer` tokens allow `+/=` (`[A-Za-z0-9_.+/=-]{12,}`) and Windows/POSIX home-path redaction scrubs usernames containing spaces (`C:\Users\First Last\...`, `/home/first last/...`).
   - Hardened `run_claude_kill_mid_task` to assert `proc.poll() is None` before `proc.kill()`, record `killed_while_alive`, fail closed if `prepare_task` `tool_result` was never observed while alive, and reject an empty `claude_session_id`.
3. **Criterion 5 Evaluator & Alternate Branch Naming (`scripts/rehearse_m2.py`, `tests/integration/test_sp4_m2_rehearsal.py`):**
   - Updated `_execute_killed_session_review` to assert `saw_prepare_before_kill is True`, `killed_while_alive is True`, and non-empty `claude_session_id` before labeling `live_killed_host_stream_bound_by_driver`, and to handle `skill_review_pending` (`0` rows in `skill_review_windows`) alongside `skill_review_windows` settlement.
   - Renamed `cancelled_window_reason` -> `pending_or_cancelled_reason` in `_run_fixture_pending_fallback_control`, regenerated [`fixture-m2-receipt.json`](sp4-5-m2-receipts/fixture-m2-receipt.json), and added unit coverage in `tests/integration/test_sp4_m2_rehearsal.py` (`test_redact_text_and_sanitize_json_masks_windows_paths_and_tokens` + `test_native_kill_provenance_fails_closed_without_live_kill_and_session_id`).

---

## 3. Static, Architecture & Leak-Scan Verification

All checks below ran after all Phase-4 code/test/fixture edits (with stale `*.pyc` cleared and `PYTHONPYCACHEPREFIX` isolated in `$env:TEMP`):

| Gate | Command | Result |
|---|---|---|
| **`src/` Line Cap** | `src/**/*.py <= 600` LOC check | `OVER600: []` (`0` violations) |
| **Lint** | `uv run --locked --python 3.14 ruff check src tests scripts` | `All checks passed!` (`rc=0`) |
| **Strict Typing** | `uv run --locked --python 3.14 mypy --strict src tests scripts` | `Success: no issues found in 668 source files` (`rc=0`) |
| **Import Linter** | `uv run --locked --python 3.14 lint-imports` | `Analyzed 361 files, 2582 dependencies. Contracts: 2 kept, 0 broken.` (`rc=0`) |
| **Architecture & M2 Harness** | `uv run --locked --python 3.14 pytest tests/architecture/test_imports.py tests/architecture/test_remediation_i2_os01.py tests/architecture/test_t9_ci_seal.py tests/integration/test_sp4_m2_rehearsal.py -v` | **`23 passed in 20.71s`** (`9 + 4 + 4 + 6`, `rc=0`) |
| **Secret & Private-Path Scan** | Regex scan across all `docs/notes/2026-12-06..09-*.md`, `sp4-0-receipts/*.json`, `sp4-5-m2-receipts/*.json`, and this dossier | **`0` leaks** (`sk-or-v1-`, `sk-`, `sb_tok_`, `Bearer`, and private `C:\Users\<user>`/`/Users/<user>`/`/home/<user>` absent; only pre-existing historical `docs/notes/2026-12-05-sp3-o11a-b-results.md` from SP3 retains an older path string) |

---

## 4. Full Windows Dual-Python Acceptance Suite (`5272 / 5272` Tests)

### 4.1 Python `3.14.3` (Full Single-Process Run)

- **Interpreter:** `.venv\Scripts\python.exe` (`Python 3.14.3`)
- **Command:** `uv run --locked --python 3.14 pytest "--junitxml=$env:TEMP\sp4-6-junit-py314.xml" -q -rfEX`
- **Outcome:** **`5212 passed, 60 skipped in 2390.47s (0:39:50)`** (`5272` collected, `0 failed`, `0 errors`, `0 XPASS`, `rc=0`)
- **JUnit XML (`$env:TEMP\sp4-6-junit-py314.xml`, `894,690` bytes):** `sha256:96085e6448b654e8ed0b76adcfc9fd497cc2431d243fad9ba36fb050c6091947`
- **Exact Breakdown of 60 Platform / Non-CI Symlink Skips:**
  - `42`: `POSIX-only`
  - `6`: `real Linux proc/FD identity`
  - `2`: `POSIX file modes; Windows keeps its ACL behaviour`
  - `1`: `Windows has no separate directory sync`
  - `1`: `POSIX lockf path`
  - `1`: `POSIX CLI entry replaces the process via os.execv`
  - `1`: `real Linux procfs and child TCP socket`
  - `1`: `actual Linux or macOS socket holder with unavailable exact creation metadata`
  - `4`: `[WinError 1314] A required privilege is not held by the client` (Windows non-CI file symlink privilege; S4 covered on POSIX)
  - `1`: `OS symlink creation unavailable in non-CI host: OSError`

### 4.2 Python `3.11.9` (Full Inventory Across 3 Disjoint Batches = `5272 / 5272`)

- **Environment Finding & Isolation:** The pre-existing shared `scratch\venv311` environment lacked `hatchling` (causing `--no-build-isolation --offline` wheel fixture setup errors in `inc2_installed_env`) and pointed its editable install at `sp4_review_promotion`. To verify this worktree cleanly without modifying shared scratch state, we created a clean locked Python `3.11.9` environment in `$env:TEMP\sb-venv311-p4` via `uv sync --locked --offline --python 3.11`, verified `superbrain.__file__` resolved inside `<ws>\src\superbrain\__init__.py` (including under `python -I`), and confirmed `test_i3_wheel_synthetic_lifecycle_e2e` passed (`1 passed in 23.72s`).
- **Single-Process Stack-Overflow Finding (`test_durable.py` vs `_json` on Win32 Py `3.11.9`):** Running all `5272` tests in a single Python `3.11.9` process on Windows triggered `Windows fatal exception: stack overflow` (`0xC00000FD`) in `json.loads` inside two deep-JSON recursion tests (`tests/architecture/test_gate_receipt.py:4757` and `tests/integration/test_sp4_review_input.py:4549`). Root cause verified by direct reproduction: `tests/adapters/test_durable.py:594` (sealed in `task9-seal.json`) calls `mypy.api.run(...)` in-process, which permanently raises `sys.setrecursionlimit()` from `1000` to `16384`. On Windows Python `3.11.9` (2 MB C thread stack), subsequent `json.loads` calls on depth `sys.getrecursionlimit() + 50` or `15000` exhaust the C stack inside `_json` before Python's raised `16384` recursion limit fires.
  - Note: `.github/workflows/ci.yml` 6-partition Windows CI already isolates `test_durable.py` (`part 2/6 shard 3`) from `test_gate_receipt.py` (`part 2/6 shard 1`) and `test_sp4_review_input.py` (`part 5/6 shard 3`), whereas local 4-shard `scripts/gate.py` `shard 0` places `test_durable.py` and `test_sp4_review_input.py` together.
  - **SP5/SP6 Actionable Fix Recommendation:** (1) Isolate `mypy.api.run` in `test_durable.py` (subprocess or `try/finally` `sys.setrecursionlimit` restore, under seal review), and (2) enforce an iterative JSON nesting depth cap (mirroring `src/superbrain/core/_json_parse.py` `MAX_WIRE_DEPTH = 32`) prior to `json.loads` in `parse_review_output_v1` and `scripts/gate.py`.
- **Full Python `3.11.9` Disjoint Batch Results (Zero Overlap, `396 + 66 + 4810 = 5272`):**

| Batch | Command Target | Collected | Passed | Skipped | Fail/Err/XPASS | Duration | JUnit XML SHA-256 (`bytes`) |
|---|---|---:|---:|---:|---:|---:|---|
| **A** | `tests/architecture` | 396 | 392 | 4 (`POSIX-only`) | 0 / 0 / 0 | `39.80s` | `sha256:a9c5821b16bbc4dff43d493b855687baee331e127912fb2acf7cd71cd909779d` (`62,675`) |
| **B** | `tests/adapters/test_durable.py` | 66 | 64 | 2 (`1` POSIX-only, `1` Win dir sync) | 0 / 0 / 0 | `1.61s` | `sha256:f00b7955914f8209a33dbf4b7025aa8468ecb1ca3443e8c9d7b95069c2bc4ba7` (`8,815`) |
| **C** | `tests --ignore=tests/architecture --ignore=tests/adapters/test_durable.py` | 4810 | 4756 | 54 (identical 37 POSIX + 12 Linux/mode/lockf/execv + 5 Win symlink skips) | 0 / 0 / 0 | `2418.83s` | `sha256:a2d7f8920b45a2d30ead0c0cca8920149294e9447b4ab424c084aca87a65b381` (`823,700`) |
| **Combined Py `3.11.9`** | **100% of `tests/`** | **5272** | **5212** | **60** | **0 / 0 / 0** | **`2460.24s`** | **Exact `5212 passed / 60 skipped` parity with Py `3.14.3`** |

---

## 5. Whole-SP4 Eleven-Lens Audit Table

| # | Lens | Status | Whole-SP4 Verification Evidence |
|---|---|---|---|
| 1 | **Crash between two durable steps** | `holds` | Pre-commit `policy.db` reservation (`pre_job_id`, `(job_id, attempt)`), atomic `tx_commit_review_candidate` + `tx_finish_review_window`, store-first `reconcile_pending_promotions_op` across batch/variant-merge/default-switch grants, and `DaemonReviewWorker` owner-thread finalize all survive mid-flight crashes with monotonic recovery. |
| 2 | **Restore, rollback & migration rewind** | `holds` | `SkillReviewRestoreStageHook` (`brain.db v14`) and `SkillReviewPolicyRestoreStageHook` (`policy.db v11`) preserve `succeeded_*` / `history_unknown` markers, `skill_review_invocations`, `skill_review_accounting_locks`, and revoked/`approved=0` `skill_review_recipient_approvals` across single, chained, and missing-live restores, enforcing `store_schema = policy_schema + 3` fences. |
| 3 | **Old binaries, old data, version fences** | `holds` | `STORE_V14_MIGRATION` (`min_reader_version=14`) and `POLICY_V11_MIGRATION` (`min_reader_version=11`) upgrade pre-v14/pre-v11 stores cleanly while fencing older readers (`UNSUPPORTED_VERSION`); `ReviewHostReceipt` (`sp4-o9-review-host-receipt-v1`), `skill_review_prompt_v1`, and `skill_review_output_v1` reject unknown schema versions fail-closed. |
| 4 | **Every path to the same invariant** | `holds` | Both automatic post-session scans and manual `request_improvement(job_kind="skill_review")` route through `SkillReviewService` + `prepare_review_job` + `recheck_before_send`; both `OperatorService` and direct `SkillPromotionService` entrypoints enforce cryptographic SSH or sealed `VerifiedOperatorPromotionProof` verification; `I2-OS-01` keeps all OS branching inside `adapters/os/`. |
| 5 | **Concurrency, shutdown & cutoffs** | `holds` | `DaemonReviewWorker` executes `ReviewRunnerPort.run` off the owner thread with `_generation` fencing across `rebind_after_restore` and bounded `begin_stop`/`join_worker`; Win32 `CREATE_SUSPENDED` + `KILL_ON_JOB_CLOSE` terminates runaway trees at `deadline_s`; single-slot `(task_id)` W1/W2 gating prevents concurrent job races. |
| 6 | **Authority, identity & scope** | `holds` | Source provenance requires `sent_to_recipient` + `completed_model_call_id` + `has_source_read_acl` (`(repo_id, checkout_id, principal_id)`); `prepare_task` isolates `SkillReviewSeam` by ACL/checkout/single-session; promotion writes `project`-scoped drafts/patches (`adopt=False`) unless signed under `ApprovalAction.SKILL_PROMOTE` (`HIGH`) with owner-only `§8.7` content checks. |
| 7 | **Fail closed at limits & on the unknown** | `holds` | Unconfigured quota defaults to `0` (`quota_exhausted`); missing/expired/fixture/untrusted-build/drifted O9 receipts default to `unknown` (`0` spawns, `profile_unverified`); unverified `ssh_verifier=None` fails closed; missing live DB locks accounting (`accounting_locked`) and marks pre-recovery tasks `history_unknown`; `parse_review_output_v1` rejects `NaN`/`Infinity`/duplicate keys/`adopt!=False`. |
| 8 | **What actually left, and to whom** | `holds` | Outbound `skill_review_prompt_v1` (`<= 32 KiB`) includes only verified `sent_to_recipient` items matching live `RecipientProfile` (or non-revoked `NewRecipientApprovalRecord`), strips internal IDs/tokens, redacts `scripts/rehearse_m2.py` receipts via `redact_text` (`0` leaks), and blocks `blocked_by_policy` `material_refs` and cross-repo private `Evidence` leaks. |
| 9 | **The world outside the daemon** | `holds` | O9 `pin_and_verify_profile_for_spawn` + `open_pinned_scratch_dir` + `pin_isolated_home_tree_for_launch` hold Win32 `FILE_SHARE_READ` / `FILE_SHARE_PIN_DIR` handles across verification and `Popen`, preventing binary/config/scratch TOCTOU swaps; `GuardedReviewRunner` probes real `claude.EXE` (`2.1.337`) and refuses `codex.EXE` (`0.174.0`) headless review; M2 Criterion 3 rejects local same-digest `SKILL.md` reads. |
| 10 | **Evidence & oracles** | `holds` | Full Windows dual-Python parity (`5212 passed, 60 skipped` on both Py `3.14.3` and Py `3.11.9`), live Win32 O9 receipts, live Win32 2-host M2 receipt (`native-m2-receipt.json`) + deterministic fixture twin (`fixture-m2-receipt.json`), and isolated single-fault mutation kills verified across SP4-0..SP4-5 (`252/252` + `14/14` + `23/23` + `23/23` + `5/5`). |
| 11 | **The document agrees with itself** | `fixed here` | Fixed `599 -> 590` and `cancelled_window_reason -> pending_or_cancelled_reason` in `2026-12-09-sp4-5-m2-native-report.md` and `fixture-m2-receipt.json`; all SHAs, digests, JUnit XML stats, 29-file seal hashes, and SP5/SP6 contracts in this dossier match observed tool outputs and repository state. |

---

## 6. Exact SP5 / SP6 Handover Contracts

- **Frozen Wire Schema (`schemas/mcp-tools-v2.json`, `sha256:109906c1...`):**
  - `request_improvement(job_kind="skill_review")` -> `RequestImprovementResult(job_id, state)` or `ErrorEnvelope` (`CAPABILITY_UNAVAILABLE` for `quota_exhausted`, `accounting_locked`, `profile_unverified`, `flag_disabled`, `no_valid_recipient`, `skill_review_history_unknown`; `REVISION_CONFLICT` for slot conflict or `skill_review_result_lost`; `IDEMPOTENCY_CONFLICT` on key drift). `request_improvement(job_kind="improvement")` stays `CAPABILITY_UNAVAILABLE` for SP6.
  - `prepare_task` emits `degraded_codes` (`"skill_review_pending"`, `"skill_review_result_lost"`, `"skill_review_history_unknown"`, `"pinned_variant_dormant"`) and `SkillReviewSeam(task_id, session_ref, source_window_digest, reason, material_refs)` with `reason in {"blocked_by_policy", "flag_disabled", "profile_unverified", "no_valid_recipient", "quota_exhausted", "accounting_locked"}` (`material_refs=None` when `"blocked_by_policy"`).
- **SQLite Schemas (`brain.db v14` / `policy.db v11`, `store_schema = policy_schema + 3`):**
  - **`brain.db v14`:** `skill_review_slots`, `skill_review_windows`, `skill_review_markers`, `skill_review_task_epochs`, `skill_review_restore_state`, `skill_review_pending`, `skill_variant_merges`, `skill_dormant_states`, `skill_default_proposals`.
  - **`policy.db v11`:** `skill_activation_grants_v11`, `skill_promotion_grants`, `skill_promotion_grant_items`, `skill_review_quota_configs`, `skill_review_invocations`, `skill_review_accounting_locks`, `skill_review_recipient_approvals`, `skill_review_restore_conflicts`.
- **Services, Ports & Runtime Entrypoints:**
  - Review Runtime: `SkillReviewService` (`src/superbrain/application/skill_review.py`), `SkillReviewStorePort` / `SkillReviewPolicyPort` (`src/superbrain/ports/_skill_review_store.py`), `SkillReviewStoreAdapter` (`src/superbrain/storage/skill_review.py`), `DaemonReviewWorker` (`src/superbrain/composition/_daemon_review_worker.py`), `GuardedReviewRunner` (`src/superbrain/adapters/harness/review_profile.py`), `ReviewHostReceipt` / `ReviewProfileFingerprint` / `ReviewRunnerPort` (`src/superbrain/ports/skill_review.py`).
  - Promotion & Operator Runtime: `SkillPromotionService` (`src/superbrain/application/skill_promotion.py`), `OperatorService` / `make_operator_executor` (`src/superbrain/application/approvals.py`, `src/superbrain/composition/operator_entry.py`), `CanonicalPromotionManifest` / `VariantMergeProposal` / `DefaultSwitchProposal` (`src/superbrain/domain/skills/promotion.py`), `ApprovalAction.SKILL_PROMOTE` (`"skill_promote"`), and `ReviewApplyService` Q25 pre-approval guard (`src/superbrain/application/review_apply.py`).
  - Remaining SP4-5/SP5 Note: `scripts/rehearse_m2.py` executes `_execute_killed_session_review` with explicit `capture_provenance="live_killed_host_stream_bound_by_driver"` because real OS process kill + idle-TTL `in_progress_unknown` liveness transition (`360s`) is bound by the test/rehearsal driver; SP5/SP6 own any full-daemon background process-death detector without driver seeding.

---

## 7. Explicit O9 Remaining Backlog & Non-Goals

| Item | Current Status | Blocking / Unblocking Condition |
|---|---|---|
| **O9 on `macOS` (`darwin`)** | **Not Run** (`0` spawns enforced outside `win32`) | Implement OS-specific containment/pinning adapters in `adapters/os/` and collect native `darwin` O9 receipts. |
| **O9 on `Linux` (`linux`)** | **Not Run** (`0` spawns enforced outside `win32`) | Implement OS-specific containment/pinning adapters in `adapters/os/` and collect native `linux` O9 receipts. |
| **`claude-code` Direct Anthropic (`win32`)** | **`unknown`** (`not_probed_not_authorized`, `0` spawns) | Isolated `provider_endpoint_digest` & `account_digest`; blocked until explicit owner authorization & native O9 probe. |
| **`codex-cli` (`0.174.0`, `win32`)** | **`unsupported`** (`3/7` probes pass, `shell_tool_executed`) | Remains blocked (`0` spawns) for post-session review until Codex CLI supports non-executable/tool-free headless mode passing all 7 O9 probes. |

---

## 8. `.verification/task9-seal.json` 29-File Audit & Reseal Plan

- **Audit Result (`4f39930..HEAD`):** Out of `312` selectors/files in `.verification/task9-seal.json`, **`283` files are byte-identical** to `4f39930` (`0` missing files) and **`29` files changed**. Every single changed hunk across all `29` files was directly inspected in `git diff -U1 4f39930..HEAD` (`878` diff lines): every diff is strictly the Phase-1 schema version bump (`brain.db` `13 -> 14`, `policy.db` `10 -> 11`, plus corresponding future-version fence checks `14 -> 15` / `11 -> 12` and `12/9 -> 13/10`), with **zero** weakened assertions and **zero** unauthorized edits to any other sealed file.
- **Protocol:** `.verification/task9-seal.json` remains **UNMODIFIED** in Step 1. Once `@reviewer` (Stage 1) and `@codex-reviewer` (Stage 2) audit these 29 files and explicitly authorize resealing, Step 2 runs `.verification/test_lock.py seal` preserving the exact `312` `selectors`, verifies `test_lock.py check` + `test_t9_ci_seal.py`, commits `sp4-6: reseal task9-seal.json after Codex acceptance`, and obtains final dual sign-off.

| # | Sealed File (`git diff 4f39930..HEAD`) | Pre-Bump SHA-256 (`4f39930` / `task9-seal.json`) | Post-Bump SHA-256 (`HEAD`) | Diff Scope |
|---:|---|---|---|---|
| 1 | `tests/application/test_bootstrap_and_doctor.py` | `sha256:01c22651a8c267344c5b8f36c2efde520c679e61304176d544ff56426078e090` | `sha256:087701dd18d85a25696705b5abccbc325a0e44d4c009ef92df44418380623977` | `v13/v10 -> v14/v11` |
| 2 | `tests/integration/test_apply_backup_mode.py` | `sha256:ecd9d32eec4cf533588f199f87347e9db874ddcb09453b8edeca3956277be2ea` | `sha256:13274fa903a90ad4866aaf5d5f5c54aae6fa43813eb5a54eef79710f061c4653` | `v13/v10 -> v14/v11` |
| 3 | `tests/integration/test_capture_ack_and_crash_matrix.py` | `sha256:b6fddc53720419ee437c2c736b3104d8cd6225b787a5f3857e9fd02900e3cb35` | `sha256:36231f8b61d58c17509b98678696b607e0ff13fe743820be1045cad4d4658509` | `v13/v10 -> v14/v11` |
| 4 | `tests/integration/test_capture_mcp_coexistence.py` | `sha256:2a4144c1df905b488117b25fb7f96c111aacc9c4327f2af9c4bd72d50d4a6d` | `sha256:fd164e7989425720b48ee1220d5ce4145bc4a261977257328393be4d01aa4a51` | `v13/v10 -> v14/v11` |
| 5 | `tests/integration/test_cli_init_and_authority.py` | `sha256:86495047b88cd532de0242ad376b3e20092968a8c3ad4a08551c0b33e2f52860` | `sha256:40a733a20003ad0ea403c4a19b4d0b1a1fb585a69f9b8bd0b45b3127d7441faf` | `v13/v10 -> v14/v11` |
| 6 | `tests/integration/test_doctor_cli.py` | `sha256:73efb8f676f7f7515702366055bdfe9ea6a6bcd3a3d36218ad273797202cd90c` | `sha256:60c54de1e9303bd8a537402c7bdce5fdccf8dd9bba88c0b04d5a8d19967cdeda` | `v13/v10 -> v14/v11` |
| 7 | `tests/integration/test_i3_wheel_e2e.py` | `sha256:a2988e557608b1200c7867c566b171eb8593be4d781eaed7f75c8b9062375d65` | `sha256:1e31bac346e06f44b63643972314591ac740ba1a9d35f852cc301def3a6f450b` | `v13/v10 -> v14/v11` |
| 8 | `tests/integration/test_kernel_cli.py` | `sha256:8702663778ded1ed9b9815162ba9b88c28a474b6fc9e4aef7f8d8322667954f5` | `sha256:c2848a450a69ae0ad110a514f817049c12be1d8e6e176c0682fcfec9e13dbd5d` | `v13/v10 -> v14/v11` |
| 9 | `tests/integration/test_kernel_daemon.py` | `sha256:05446b22129ac868abb3532e9964acc540372c28fde8dad2c7f7f76b83b02d07` | `sha256:04501f0eeedf9641a2c1b0a6023c8c7ef683e3c2fe009ab5c5b69f3c0f53b736` | `v13/v10 -> v14/v11` |
| 10 | `tests/integration/test_kernel_privacy_persistence.py` | `sha256:cd4407e956b88cee31dfff69fbb9006b02cfd3a7b7ea8099e8de8f342a7a5ebb` | `sha256:0425fdd7d899a8bd3b2c1ed5ee043a2c8dcf1a62b425efb8998ed1c970c67f0b` | `v13/v10 -> v14/v11` |
| 11 | `tests/integration/test_sp2_5_production_wiring.py` | `sha256:ab256d84b396b2da24533b5d153f820026cf151e06b9753462aa7ce256419291` | `sha256:c73cc4f4f7652ec9ffb9202f89c660ac66bb32898faf4817a4a0961b6998c808` | `v13/v10 -> v14/v11` |
| 12 | `tests/integration/test_sp2_i2_wheel_compat.py` | `sha256:bfa447004d89e8bcc7cec9319e2b23c4dabba549c1cfef5dcc3479c7bf178335` | `sha256:0a66ef6c2148b5614dbdd2bf6b84263b099e0c012b7977eaae69100cddf94a12` | `v13/v10 -> v14/v11` |
| 13 | `tests/integration/test_sp2_store_v7_migration.py` | `sha256:5c9a5f3ae3db172e83bc9b91324c96208441d0b1b949d358bdba1de26c2a0bf6` | `sha256:8d08712f57643d3bbada41669dc5bddee5fda34091886eb0193a207ee2d0afe9` | `v13/v10 -> v14/v11` |
| 14 | `tests/integration/test_sp2_store_v7_shape_and_refs.py` | `sha256:b2f83bcbf720eb129029f02fc3fad4793dfe0ff69ae6fb7efe4d18c3ec44e970` | `sha256:8447ebe3b24421790c0c291a06cfb592e38637b8f68f31807a170709bef8eabd` | `v13 -> v14` |
| 15 | `tests/storage/test_doctor_snapshot.py` | `sha256:08267266a14bf181d44b5636f1be0353c606778d4875ab3d211b28f646513f53` | `sha256:ae8ba21f047299f0e665fa7d91813fa8be08e074a327994eec3077f04b987048` | future fence `14/11 -> 15/12` |
| 16 | `tests/storage/test_dual_store_session_binding.py` | `sha256:0ad4ee0b25b7ec13b77081f2dfa731937336792ccdd267ba7302c83608389450` | `sha256:bd0acc5950e626b3ab20abfc64aab11417c5c4b78c617b2ada1bc4e1544805c8` | `v10 -> v11` |
| 17 | `tests/storage/test_handoff_restore_and_epochs.py` | `sha256:b77e2814bc2518e61a78e3ccaee966e24bb6242d85f197734ee1d3c80700690d` | `sha256:5248d1b38f389fce890bbd2bde883c0ddc9053cb3ff77bf1823b5847b4100790` | `v13 -> v14` |
| 18 | `tests/storage/test_i3_4_storage_regressions.py` | `sha256:ef7579c937ed08b8a0905d85864fb77d40778101f54009ba5774dafe213ebd4a` | `sha256:4c51735d2b413fbed940a814b5c3689e45df39537fe13405bba34ce216f8576c` | `v13/v10 -> v14/v11` |
| 19 | `tests/storage/test_kernel_idempotency.py` | `sha256:633770804fff382519a23ac8fe1d68e82a41fff811755b1e2967ae2a31519b68` | `sha256:1487e149153b9338491de17a4c7e2357844656615b5ed8f204972d59722dbd60` | `v13/v10 -> v14/v11` |
| 20 | `tests/storage/test_kernel_identity.py` | `sha256:947f443a20553e59f24e3a4e12f7bb3c5d3402a40abf83f4544fbb3c9b0e4616` | `sha256:44d9eb8ef219a3911b936331581626a0319007d8bed11eca01b8549e72e1c590` | `v10 -> v11`, `next_ver 11 -> 12` |
| 21 | `tests/storage/test_kernel_jobs.py` | `sha256:cd08c36db91a800e2f4911e2b7e99534331033b7b8e2115fca0858ef3b4c7542` | `sha256:0a79a83aa9e5f6b3dcf076b4e11899b235c25159379cb77d4661c40943a42b5f` | `v13/v10 -> v14/v11` |
| 22 | `tests/storage/test_kernel_migration.py` | `sha256:aea0a439f6acc337bbe96875530f6b0a0958be17b14077b436577b0a01c96f08` | `sha256:69f08ed38f410f2e2ba6f47ce1b42ee965745707fbde21a5d5101109c2401fb1` | `v13/v10 -> v14/v11` |
| 23 | `tests/storage/test_kernel_revocation.py` | `sha256:ff6a0e626f6df3ff01ad1e778ee105c153be83a5a82b1f5ddcb6fbc426f1eaf7` | `sha256:f993ace922c67a3b3f85be0ee68a4c735395ae06b8192c8855a318373b00503a` | `v13/v10 -> v14/v11` |
| 24 | `tests/storage/test_policy_accounting.py` | `sha256:2cb2a0f555a7b77a0b71b9a99bf026301576a78c426c61012d9baca9b31142d8` | `sha256:d7e63f7ca354f76512cd0bed1963800d0acd27d57ad075598850ea54c634fe75` | `v13/v10 -> v14/v11` |
| 25 | `tests/storage/test_remediation_i2_t3_mirror_history.py` | `sha256:41845856cba91d212e413e807d8fcd2551e69cf4bb68cc53c7cc70a40eedf582` | `sha256:afca308ac07765fc09eaa84c3270b21fcc80904d2a3b1068624a75a30e705809` | `v13/v10 -> v14/v11` |
| 26 | `tests/storage/test_restore_epoch_and_expiry.py` | `sha256:05dfa0db6d8e896b92eb9347647e2161a9ede9587e5c2ea7a2e781e3fc6c280e` | `sha256:6fcb1baa3d102c79f5c8e95e507039ffdf42d0b5eaf7a256a4461bdfdb3c844a` | `v13 -> v14` |
| 27 | `tests/storage/test_signer_and_layer2_authority.py` | `sha256:f275c3ed4609f44540a153bee3b8c7a908b34a199a8d49b6468a1623cced26d1` | `sha256:d593ac31596af74f321193e1ca376cd838621e85b7e441948d5183c8103059b0` | `v13/v10 -> v14/v11` |
| 28 | `tests/storage/test_sp3_skill_restore.py` | `sha256:ec64c1e3ae9eb4e04a1953a5f8f820c9fe28f5d46bed9e6cd2df8c3a8b6ecc10` | `sha256:a5edc04cebf0ace02241bdf40939486f86243d69e7250878e02d6ddfe4a90d46` | `v13/v10 -> v14/v11` & fence `14/11 -> 15/12`, `12/9 -> 13/10` |
| 29 | `tests/support/crash_cases.py` | `sha256:d7cb7c1a31f0ff641a1dd3b403b0beebdf4b6dac966a290f408f1237cb5431f8` | `sha256:f0d5f4b9785d20bdd452fa2e5e7fe93e39cac225e7a634948eb73684d637f094` | `v13/v10 -> v14/v11` |
