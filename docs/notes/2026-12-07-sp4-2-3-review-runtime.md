# SP4-2 & SP4-3 Runtime, Provenance, Commit/Restore & `I2-OS-01` Verification

**Date:** 2026-12-08 · **Branch:** `swarm-sp4-review-runtime-e6dd0f44` · **Baseline (`B1`):** `a05642be2841c967ec996103fa575c1e0a352660` · **Code commits (`src/`/`tests/`):** `5557dbc` (`sp4: complete SP4-2 provenance runtime, SP4-3 commit/restore, I2-OS-01, and host-profile pyc fixes`) + `e2e8de7` (`test(sp4-2): strengthen pre-send policy drift zero-invocation assertion`)

---

## 1. Summary of Deliverables

1. **`I2-OS-01` OS-Boundary Extraction (`59 OsBoundaryViolation` -> `0`):**
   - Moved OS-specific checks and Win32/POSIX primitives (`ctypes`, `msvcrt`, `sys.platform`, `os.name`, `tempfile.gettempdir*`, `platform`, etc.) out of `src/superbrain/adapters/harness/{_bounded_pipe.py,_env_isolation.py,_process_identity.py,_process_tree.py,_profile_binding.py,_scratch_win32.py,_win32_job.py,review_profile.py}` into `src/superbrain/adapters/os/{_o9_platform.py,_o9_process_identity.py,_o9_scratch_win32.py,_o9_win32_job.py}` while keeping all `src/**/*.py <= 600` LOC and `lint-imports` layer contracts intact.
   - Refreshed all three live O9 host probe receipts in [sp4-0-receipts/](sp4-0-receipts/) on `CODE_SHA=e2e8de7` (`build_digest = sha256:b9938ff6d5087c524a98801c74c1c17315dab14c805e3be36d5fe0d7e2483522`): `claude-openrouter` (`rcpt-sp4-o9-claude-openrouter-76f77596`, **`7/7 verified`**), `fixture` (`rcpt-sp4-o9-fixture-491c2ed0`, **`7/7 verified`**), and `codex-cli` (`rcpt-sp4-o9-codex-cli-b415fae2`, **`3/7 unsupported`**, `tool_restriction=shell_tool_executed`), recorded in [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md).
2. **Combined-Pytest `python -I` `.pyc` Verification (`tests/integration/test_sp4_review_host_profile.py`):**
   - Updated `_admit_collected_sibling_superbrain_modules` / `_verify_cached_pyc_fresh` so when another test in the same `pytest` process (e.g. `tests/storage/test_sp3_skill_restore.py` spawning `python -I`) compiles or recompiles a `.pyc` for an already-admitted `superbrain.*` module, `_verify_cached_pyc_fresh` validates the `.pyc` bytecode/header/code parity against `_IMPORTED_CODE_SHAS` before accepting it, while failing closed on unverified/tampered `.pyc` or source drift and leaving standalone `scripts/probe_o9_hosts.py` strict.
   - Combined execution of `tests/storage/test_sp3_skill_restore.py` + `tests/integration/test_sp4_review_host_profile.py` in a single `pytest` process passes (`141 passed, 1 skipped`).
3. **SP4-2 Real Provenance, Prompt/Output v1 & Worker Wiring (`tests/integration/test_sp4_review_input.py`, `SP4_REVIEW_INPUT_SCOPE = "runtime"`):**
   - Wired `SkillReviewService`, `SkillReviewStoreAdapter`, `PolicyStore`, `GuardedReviewRunner`, `default_review_profile_resolver`, `build_default_skill_review_service`, `run_daemon_review_scan`, and `run_daemon_review_worker_step` across real SQLite stores and `daemon_entry.py` composition.
   - Enforced real provenance rehydration (`load_task_provenance`, `TaskProvenanceSnapshot`), canonical ordering (`canonical_event_order_key`), `sent_to_recipient` + `completed_model_call_id` binding, target/approved-new-recipient checks (`NewRecipientApprovalRecord`), `skill_review_prompt_v1` (`REVIEW_PROMPT_VERSION`, `<= 32_768` UTF-8 bytes `MAX_REVIEW_PROMPT_BYTES`), internal-metadata token suppression (`_item_internal_tokens`, `_live_internal_tokens`, `_content_carries_internal_ref`), all exclusion gates (`local_only_exposure`, `unknown_exposure`, `source_expired`, `source_quarantined`, `source_tombstoned`, `read_acl_denied`, `recipient_mismatch_unapproved`, `wrong_binding`, `cross_session_event`, etc.), and pre-send + retry reverification (`prepare_review_job` -> `recheck_before_send` right before `reserve_provider_invocation_and_quota` so mid-flight drift aborts with `spawned=False`, `0` spawns, and `0` rows inserted into `p_provider_invocations_state`).
   - Added strict `parse_review_output_v1` (`MAX_REVIEW_OUTPUT_BYTES = 128 * 1024`, rejecting `NaN`/`Infinity`, extra keys, `adopt != False`, invalid/negative `cost_usd`): `no_candidate` commits `succeeded_no_candidate` + durable `(task_id, binding)` marker with `result_ref=None`; parse errors finalize as `cancelled`/`discarded` (`parse_error`) retaining reservation accounting (`spawned=True`).
4. **SP4-3 Transactional Commit, Settlement, Two-Store Restore & `prepare_task` Fallback (`tests/integration/test_sp4_review_commit_restore.py`):**
   - Implemented real transactional commit (`prepare_candidate_commit_payload` in `_skill_review_commit_prep.py` + `tx_commit_review_candidate` in `_skill_review_commit.py`): commits `draft` or `patch` linked to repo `Evidence`, `Episode`, and `project`-scoped `SkillRevision` without creating `ChangeProposal`, `SkillActivationGrant`, pins, or `owner` default changes; runs `PrivacyFilter` prior to commit (`privacy_filter_rejected` while retaining accounting) and aborts conflicting mid-job commits (`agent_already_submitted_skill`, `binding_mismatch`, `session_reopened`, `blocked_by_policy`, `flag_disabled`, `marker_superseded`), allowing subsequent window `W2` to succeed cleanly.
   - Enforced zero-spawn vs spawned accounting invariants (`is_nonzero_decimal_cost`, `require_utc_day` in `_policy_skill_review_schema.py`, `settle_skill_review_invocation` in `_policy_skill_review.py`, `finish_review_window_and_settle` + `reconcile_pending_review_settlements` in `_skill_review_lifecycle.py`, and `execute_review_job_op` pre-spawn `CAPABILITY_UNAVAILABLE` handling in `_skill_review_exec.py`), including UTC midnight rollover, `outcome_unknown`, configured daily limit (`20`) vs fail-closed unconfigured (`0`), and policy-lock enforcement.
   - Verified two-store restore (`SkillReviewRestoreStageHook` in `_skill_review_restore.py` + `_policy_skill_review_restore.py`) in `test_sp4_3_commit_and_two_store_restore` (`skill_review_result_lost` on missing restored result) and `test_sp4_3_history_unknown_and_accounting_lock` (`skill_review_history_unknown` on divergent/lost live task history and fail-closed accounting lock until explicit policy reconciliation).
   - Implemented `prepare_task` fallback (`query_prepare_task_seam`, `query_checkout_pending_seam_candidates`, `build_skill_review_fallback`, `_handoff_render.py`) and verified in `test_sp4_3_prepare_task_latency_budget_and_blocked_fallback` (§20 cases `90`, `98`, `108`): real execution latency within `<= 1.5s`, ACL-filtered readable refs only for `skill_review_pending`, and `blocked_by_policy` with `material_refs` completely absent when `manual_submission=False`.

---

## 2. Owned Surface Inventory (`a05642be..e2e8de7`, All `src/` `<= 600` LOC)

| File | LOC | SHA-256 Digest |
|---|---:|---|
| [src/superbrain/adapters/harness/_bounded_pipe.py](../../src/superbrain/adapters/harness/_bounded_pipe.py) | 256 | `sha256:65c05b23823508ec22ac804cc1da8ca57f8b73713d488f1129151bd62f8b61a1` |
| [src/superbrain/adapters/harness/_env_isolation.py](../../src/superbrain/adapters/harness/_env_isolation.py) | 552 | `sha256:687842e1176232d612e0d784a12944f38bd43461ce8c8cb1df0d441bb8167148` |
| [src/superbrain/adapters/harness/_process_identity.py](../../src/superbrain/adapters/harness/_process_identity.py) | 211 | `sha256:53561b5e6d95eada343a74546a8b309020b9d6e57a110b9682c075b7a7ddfa69` |
| [src/superbrain/adapters/harness/_process_tree.py](../../src/superbrain/adapters/harness/_process_tree.py) | 573 | `sha256:7df177787ca79e8057fd0ba762e521b8138b3fa820fa38d4445d238b5e410d69` |
| [src/superbrain/adapters/harness/_profile_binding.py](../../src/superbrain/adapters/harness/_profile_binding.py) | 595 | `sha256:7e8825d11a967f384076d6a0b6ea7303a64e51b4deb25a3af9a7051397d0b74d` |
| [src/superbrain/adapters/harness/_scratch_win32.py](../../src/superbrain/adapters/harness/_scratch_win32.py) | 67 | `sha256:6719093fc0f097ba387ec973c857b8d6e2054ba765ca9b84476984c96bb201f4` |
| [src/superbrain/adapters/harness/_win32_job.py](../../src/superbrain/adapters/harness/_win32_job.py) | 78 | `sha256:5d31487a300f0b4bc107ee441d32d958e2a79058c104283755d647039260d995` |
| [src/superbrain/adapters/harness/review_profile.py](../../src/superbrain/adapters/harness/review_profile.py) | 561 | `sha256:8d3c96f9f9a30a5f2c95a0e87067e637795c5ab7011856b2c99410de6d891ff6` |
| [src/superbrain/adapters/os/_o9_platform.py](../../src/superbrain/adapters/os/_o9_platform.py) | 94 | `sha256:ecd04ce7d9d001ffec2642486e84ef46d352ae8911fddaf124a57cd7b0ae59f9` |
| [src/superbrain/adapters/os/_o9_process_identity.py](../../src/superbrain/adapters/os/_o9_process_identity.py) | 588 | `sha256:71bd9a6b3b1fda06095223c70b6b8ad8b1bc7ce8adece4f2231b86e82964c910` |
| [src/superbrain/adapters/os/_o9_scratch_win32.py](../../src/superbrain/adapters/os/_o9_scratch_win32.py) | 420 | `sha256:200e939e93c3e03fbd8bf995918c4ea3c619815f0790c6ca1eb56cefdc050a28` |
| [src/superbrain/adapters/os/_o9_win32_job.py](../../src/superbrain/adapters/os/_o9_win32_job.py) | 318 | `sha256:514ac4ff90160c1b300078063ed36fb5e9e42b211e191854c3aa3f1c5581add9` |
| [src/superbrain/application/_handoff_render.py](../../src/superbrain/application/_handoff_render.py) | 294 | `sha256:02c965f51a56632ef503d34fb3d5b94f7ef32bcca6fa80d71f7f5053614981d4` |
| [src/superbrain/application/_skill_review_commit_prep.py](../../src/superbrain/application/_skill_review_commit_prep.py) | 346 | `sha256:a2e6cbdb39e3d54752b885cd8b82a1ff1ea7ea9a63f856a8401d467f51935936` |
| [src/superbrain/application/_skill_review_context.py](../../src/superbrain/application/_skill_review_context.py) | 250 | `sha256:440f161588ba9b984aa4960e30e37aaafc4a22d250523d13b33e760a07f7be5a` |
| [src/superbrain/application/_skill_review_exec.py](../../src/superbrain/application/_skill_review_exec.py) | 507 | `sha256:d66345e61ad88fa562a9be363f221fa6fc51cde8909dda5b882267c57ad6e1fa` |
| [src/superbrain/application/_skill_review_lifecycle.py](../../src/superbrain/application/_skill_review_lifecycle.py) | 525 | `sha256:153cc7665143758fae0d51953ff1203f555b07514ab27b6c4c08a540a5e848ca` |
| [src/superbrain/application/_skill_review_mcp.py](../../src/superbrain/application/_skill_review_mcp.py) | 389 | `sha256:0e5e7f962c76d6c349ac5a403e1df2596cffa94f831878c981cf47ebf7e4e95d` |
| [src/superbrain/application/_skill_review_preflight.py](../../src/superbrain/application/_skill_review_preflight.py) | 470 | `sha256:efc603dec05de1c6c7e9e530a2ff582742fd9bb346786bdeb3d8d8437c723f6a` |
| [src/superbrain/application/skill_review.py](../../src/superbrain/application/skill_review.py) | 597 | `sha256:3f6dd99ec411fb759e9d799ceb98fd036eb35c498d4d10339e70ef862ff30b8e` |
| [src/superbrain/composition/_daemon_handoff_factory.py](../../src/superbrain/composition/_daemon_handoff_factory.py) | 307 | `sha256:dabbbc42d99097839f3f6a69c7924c01b2c4739188a1c3e48552ae6f275aece3` |
| [src/superbrain/composition/daemon_entry.py](../../src/superbrain/composition/daemon_entry.py) | 576 | `sha256:725fa3936eb02b509da0046e19580fb8f4232bb7a4359bb1e295e1d6a37e692f` |
| [src/superbrain/domain/improvement/__init__.py](../../src/superbrain/domain/improvement/__init__.py) | 75 | `sha256:b4d105fbff67c2575deec53402c1859f89336a148b6230b56c6c15f4e525e0f7` |
| [src/superbrain/domain/improvement/_review_models.py](../../src/superbrain/domain/improvement/_review_models.py) | 497 | `sha256:d7fa7c2c619883e0fe9beb1e2df1adb3f650f695b85d65b0db8cca642557ea8a` |
| [src/superbrain/domain/improvement/admission.py](../../src/superbrain/domain/improvement/admission.py) | 102 | `sha256:b2f656fb89a072e0db8d8ab330aa840d4703f959d4523a7656b7008e6bc954ee` |
| [src/superbrain/domain/improvement/review_input.py](../../src/superbrain/domain/improvement/review_input.py) | 595 | `sha256:c2956f83b110467d1873dd09b4126bc13abfacf81d9c1d821c00a1eaf7756953` |
| [src/superbrain/domain/improvement/review_output.py](../../src/superbrain/domain/improvement/review_output.py) | 191 | `sha256:c108bad2379878448c9c7fce294e04aaba5d2c932f9432573a5874b27e69faf3` |
| [src/superbrain/ports/_skill_review_store.py](../../src/superbrain/ports/_skill_review_store.py) | 533 | `sha256:7e5fdb635ea66e894ad7abb5504ad2263342317302f07aae50992cfd30ab7c3e` |
| [src/superbrain/storage/_policy_skill_review.py](../../src/superbrain/storage/_policy_skill_review.py) | 587 | `sha256:44d118d8c109165483c5bbf01cd9a8719b70ca409f6ea96861b1c999fef5104c` |
| [src/superbrain/storage/_policy_skill_review_schema.py](../../src/superbrain/storage/_policy_skill_review_schema.py) | 253 | `sha256:a5c4fd40950c2e6f795fd21077f36d84f29a6ed32a902839b4355289b84badb7` |
| [src/superbrain/storage/_skill_review_commit.py](../../src/superbrain/storage/_skill_review_commit.py) | 242 | `sha256:6d35cd7007f5107c638ceb0fdf4aa2db44eebe94ab10313f580ac79c420d1056` |
| [src/superbrain/storage/_skill_review_provenance.py](../../src/superbrain/storage/_skill_review_provenance.py) | 526 | `sha256:c27dfc876a500d33cedcce9824e7b588766a7d9ac96d1a4155360433b580ea20` |
| [src/superbrain/storage/_skill_review_seam.py](../../src/superbrain/storage/_skill_review_seam.py) | 171 | `sha256:8b31a6eb2f544da57d52244a635b76b21cd07d4dab33cc97340bd346ae220fd5` |
| [src/superbrain/storage/skill_review.py](../../src/superbrain/storage/skill_review.py) | 339 | `sha256:ca31b69aed3e6f4260d9683a368e3e22899fbd0884dd5349c60e32514aab2b1d` |
| [tests/integration/test_sp4_review_commit_restore.py](../../tests/integration/test_sp4_review_commit_restore.py) | 1331 | `sha256:ebe648f6254d6c9394e0f996a5f3606c5dbb785e9c035319151bb5d069d2c1bd` |
| [tests/integration/test_sp4_review_host_profile.py](../../tests/integration/test_sp4_review_host_profile.py) | 14381 | `sha256:e042f2eb54c7934f60145df3288e4a0ee813c8f96d5b003f1b93ac262ec32ad2` |
| [tests/integration/test_sp4_review_input.py](../../tests/integration/test_sp4_review_input.py) | 4524 | `sha256:b04f02e5b7a0814db3b6a7ac5fab77b8bf45c23eb88a0ac251af1cca2f130790` |

---

## 3. Observed RED -> GREEN Receipts

1. **Combined-Pytest `python -I` `.pyc` Recompile Failure -> Fix:**
   - **RED:** Running `tests/storage/test_sp3_skill_restore.py` alongside `tests/integration/test_sp4_review_host_profile.py` in a single `pytest` command produced **`11 failed`** on `test_s2_r9_f2`..`test_s2_r20_f1` because `test_sp3_skill_restore.py` spawned `python -I` writing fresh `.pyc` bytecode (`skill_review.cpython-314.pyc` / `__init__.cpython-314.pyc`) mid-process when pre-test `.pyc` existed (`pyc_sha != pre_pyc`) and `_admit_collected_sibling_superbrain_modules` only handled `pre_pyc == "__ABSENT__"`.
   - **GREEN:** Verified recompiled `.pyc` parity against `_IMPORTED_CODE_SHAS` via `_verify_cached_pyc_fresh` (`tests/integration/test_sp4_review_host_profile.py`): `uv run pytest -q tests/storage/test_sp3_skill_restore.py tests/integration/test_sp4_review_host_profile.py` -> **`141 passed, 1 skipped in 216.35s`** (`1` skip is OS symlink test unavailable on non-CI Windows host).
2. **SP4-3 Zero-Spawn Quota Release & General Policy-Lock Pre-Spawn Handling -> Fix:**
   - **RED:** Pre-send blocked exits (`spawned=False, counted=False`) previously left `"0"` non-unknown settled cost in `p_provider_invocations_state` or let general `accounting_locks` `BrainError(CAPABILITY_UNAVAILABLE)` escape before cleanup/fallback.
   - **GREEN:** Added `is_nonzero_decimal_cost` + `require_utc_day` (`_policy_skill_review_schema.py`), `settle_skill_review_invocation` (`_policy_skill_review.py`), `has_prov_charge` ignoring settled `"0"` (`_skill_review_lifecycle.py`), and `cost_usd="unknown"` + `CAPABILITY_UNAVAILABLE -> accounting_locked` catch (`_skill_review_exec.py`): `uv run pytest -q tests/integration/test_sp4_review_commit_restore.py` -> **`5 passed in 11.01s`**.
3. **SP4-2 Mid-Flight Policy Drift Pre-Send Gate Hardening -> Fix (`e2e8de7`):**
   - **RED (`tests/integration/test_sp4_review_input.py`):** Initial mid-flight drift check failed (`1 failed, 19 passed in 2.88s`, `reason_code='no_qualifying_signal'`) before seeding `signal="error_fixed"` and toggling `post_session_review_enabled=False` on the 2nd `load_task_provenance` call right before `recheck_before_send`.
   - **GREEN:** `uv run ruff check tests/integration/test_sp4_review_input.py && uv run mypy && uv run pytest -q tests/integration/test_sp4_review_input.py` -> **`20 passed in 2.66s`**, asserting `prov_calls["n"] == 2`, `res_mid.spawned is False`, `res_mid.reason_code == "blocked_by_policy"`, `res_mid.fallback is not None`, and `SELECT COUNT(*) FROM p_provider_invocations_state WHERE job_id = ? == 0`.

---

## 4. Isolated Single-Fault Behavioral Mutations (`7/7 KILLED`)

Executed in isolated temporary workspace copies (`PYTHONDONTWRITEBYTECODE=1`, `superbrain.__file__` verified inside each mutated copy) on `e2e8de7`:

| # | Mutant | Single Fault Injected | Target Test | Observed Kill Receipt |
|---|---|---|---|---|
| `M1` | `M1_skip_presend_recheck` | Bypassed `if not pre_gate.allowed_to_send:` in `_skill_review_exec.py` | `test_sp4_2_runtime_pre_send_and_retry_reverification_and_case88_89` | `rc=1`: `assert (1 == 0)` on `p_provider_invocations_state` row count |
| `M2` | `M2_allow_adopt_true` | Bypassed `if adopt_val is not False:` in `review_output.py` | `test_sp4_2_runtime_provenance_prompt_output_v1_and_no_candidate_marker` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M3` | `M3_no_candidate_non_null_result_ref` | Passed non-null `SkillRef` on `no_candidate` in `_skill_review_exec.py` | `test_sp4_3_commit_and_two_store_restore` | `rc=1`: `AssertionError` (`result_ref` non-`None` on `succeeded_no_candidate`) |
| `M4` | `M4_leak_material_refs_blocked_by_policy` | Emitted `"material_refs"` on `blocked_by_policy` in `_skill_review_lifecycle.py` | `test_sp4_3_prepare_task_latency_budget_and_blocked_fallback` | `rc=1`: `AssertionError` (`'material_refs' not in ...` failed) |
| `M5` | `M5_skip_admit_sibling_pyc_verify` | Dropped `verified_candidates.append(pyc_cand)` in `test_sp4_review_host_profile.py` | `test_s2_r21_f1_clean_import_no_pyc_self_sabotage_and_fixture_guard` | `rc=1`: `AssertionError: probe_o9_hosts leaked sys.dont_write_bytecode=True` |
| `M6` | `M6_commit_skip_agent_submitted_guard` | Ignored `agent_already_submitted_skill` in `_skill_review_store.py` | `test_sp4_3_concurrent_commit_conflicts_w2_and_accounting_settlement` | `rc=1`: `AssertionError` (`succeeded_draft` instead of `discarded`) |
| `M7` | `M7_zero_spawn_burns_quota_nonzero_cost` | Passed `cost_usd="0.01"` on `spawned=False` in `_skill_review_exec.py` | `test_sp4_3_concurrent_commit_conflicts_w2_and_accounting_settlement` | `rc=1`: `AssertionError` (`At index 1 diff: 1 != 0` quota burned) |

---

## 5. Dual-Python & Static Gate Verification Matrix

| Check | Command Scope | Result |
|---|---|---|
| `src/**/*.py <= 600` LOC | All Python files under `src/` | Exit `0` (`OVER_600: []`) |
| Ruff lint | `uv run ruff check src tests scripts` | Exit `0` (`All checks passed!`) |
| Import-linter | `uv run lint-imports` | Exit `0` (`Analyzed 346 files, 2415 dependencies. Contracts: 2 kept, 0 broken.`) |
| Mypy strict | `uv run mypy src tests scripts` | Exit `0` (`Success: no issues found in 649 source files`) |
| Architecture & `I2-OS-01` | `uv run pytest -q tests/architecture/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/architecture/test_t9_ci_seal.py` | Exit `0` (`17 passed in 11.36s`) |
| Combined `.pyc` regression | `uv run pytest -q tests/storage/test_sp3_skill_restore.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`141 passed, 1 skipped in 216.35s`) |
| SP4-2 runtime suite | `uv run pytest -q tests/integration/test_sp4_review_input.py` | Exit `0` (`20 passed in 2.66s`) |
| SP4-3 commit/restore/latency suite | `uv run pytest -q tests/integration/test_sp4_review_commit_restore.py` | Exit `0` (`5 passed in 11.01s`) |
| Full Py `3.14.3` suite (16 test files) | `test_imports`, `test_remediation_i2_os01` (arch & storage), `test_t9_ci_seal`, `test_restore*`, `test_remediation_c02_*`, `test_sp3_skill_restore`, `test_restore_and_migration_i3`, `test_i3_4_restore_regressions`, `test_sp4_review_host_profile`, `test_sp4_review_input`, `test_sp4_review_commit_restore`, `test_sp4_review_admission`, `test_sp4_skill_promotion` | Exit `0` (`831 passed, 1 skipped in 301.12s`; skip is OS symlink unavailable on non-CI Windows) |
| Full Py `3.11.9` parity (same 16 files) | `venv311` (`3.11.9`), cleared `cpython-311` `.pyc`, fresh `PYTHONPYCACHEPREFIX`, `PYTHONPATH=<ws>\src;<ws>` | **`829 passed, 1 skipped, 2 errors in 400.65s`** (`1` OS symlink skip; `2` `ERROR at setup` in `inc2_installed_env` at `tests/support/inc2_fixture.py:156` in `tests/integration/test_restore_and_migration_i3.py` because shared external `venv311` lacks `hatchling` for `uv build --wheel --no-build-isolation --offline`) |

---

## 6. 11-Lens Audit Table (Phase 2 Track A)

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `execute_review_job_op` sequences `prepare_review_job` -> `recheck_before_send` -> `reserve_provider_invocation_and_quota` -> runner spawn -> `parse_review_output_v1` -> `PrivacyFilter` -> atomic `tx_commit_review_candidate` (`_skill_review_commit.py`) + `finish_review_window_and_settle`; a crash mid-flight leaves an open `ProviderInvocation` reconciled by `reconcile_pending_review_settlements` (`outcome_unknown`), and failed pre-send gates never open a reservation. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Two-store restore (`SkillReviewRestoreStageHook` + `_policy_skill_review_restore.py`) reconciles missing committed results as `skill_review_result_lost`, marks divergent/lost live task history as `history_unknown`, and keeps restored quota accounting locked until explicit policy reconciliation (`test_sp4_3_commit_and_two_store_restore`, `test_sp4_3_history_unknown_and_accounting_lock`). |
| 3. Old binaries, old data, version fences | `fixed here` | Prompt/output contracts pin `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"` and `REVIEW_OUTPUT_VERSION` inside `parse_review_output_v1` (`review_output.py`), rejecting legacy or mismatched `schema_version` / extra fields; O9 receipts bind `CODE_SHA=e2e8de7` (`build_digest`) and fail closed on fixture or stale receipts via `default_review_profile_resolver`. |
| 4. Every path to the same invariant | `fixed here` | All `prepare_task`, `execute_review_job`, `run_daemon_review_scan`, and `run_daemon_review_worker_step` paths route through `preflight_review` / `prepare_review_job` / `recheck_before_send` / `execute_prepared_review`; OS-boundary checks across all 8 `adapters/harness/` modules now route uniformly through `adapters/os/_o9_*.py` (`0 OsBoundaryViolation`). |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Concurrent commit checks in `tx_commit_review_candidate` reject `agent_already_submitted_skill`, `binding_mismatch`, `session_reopened`, and `marker_superseded` (discarding/cancelling conflicting `W1` while permitting subsequent `W2`), `prepare_task` enforces `<= 1.5s` latency fallback under pending/degraded state, and Win32 Job Object containment (`_o9_win32_job.py`) kills runaway subprocess trees at `deadline_s`. |
| 6. Authority, identity and scope | `fixed here` | Commits write exclusively `Evidence`, `Episode`, and `project`-scoped `SkillRevision` (zero `ChangeProposal`, `SkillActivationGrant`, pin, or `owner` default changes); `parse_review_output_v1` rejects `adopt != False`; `prepare_task` filters `material_refs` through `has_source_read_acl` bound to the active task/session and omits `material_refs` when `manual_submission=False`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Pre-send drift, missing/fixture host receipt (`default_review_profile_resolver -> None`), unconfigured quota (`0`), locked quota (`CAPABILITY_UNAVAILABLE -> accounting_locked`), expired/quarantined/ACL-revoked sources, oversized prompts (`> 32_768` bytes) or outputs (`> 128 KiB`), `NaN`/`Infinity` JSON constants, and unverified `.pyc` caches all fail closed. |
| 8. What actually left, and to whom | `fixed here` | Prompt payload includes only canonical `sent_to_recipient` items bound to `completed_model_call_id` under verified/approved `RecipientProfile`; `_item_internal_tokens` / `_live_internal_tokens` / `_content_carries_internal_ref` suppress internal session/task/event/store identifiers, and `blocked_by_policy` fallbacks suppress `material_refs` completely (`M1`, `M4`). |
| 9. The world outside the daemon | `fixed here` | Real `claude-openrouter` (`7/7 verified`), `fixture` (`7/7 verified`), and `codex-cli` (`3/7 unsupported`) O9 probes re-executed against `e2e8de7` via `scripts/probe_o9_hosts.py`; combined sibling-test `python -I` `.pyc` generation validated against `_IMPORTED_CODE_SHAS` (`test_sp3_skill_restore.py` + `test_sp4_review_host_profile.py`: `141 passed, 1 skipped`). |
| 10. Evidence and oracles | `fixed here` | Backed by 16-file dual-Python suites (`831 passed, 1 skipped` on Py `3.14.3`; `829 passed, 1 skipped, 2 errors` on Py `3.11.9` with external `venv311` `hatchling` limitation explicitly scoped), genuine RED -> GREEN records, and `7/7` isolated single-fault behavioral mutants killed (`M1`–`M7`). |
| 11. The document agrees with itself | `holds` | All file LOCs, SHA-256 digests, commit hashes (`a05642be`, `5557dbc`, `e2e8de7`), receipt IDs/digests, `build_digest`, and test counts were measured directly after the final code/test edit and match [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md) and [sp4-0-receipts/](sp4-0-receipts/). |
