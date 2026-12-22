# SP4-2 & SP4-3 Runtime, Provenance, Commit/Restore & `I2-OS-01` Verification

**Date:** 2026-12-08 · **Branch:** `swarm-sp4-review-runtime-e6dd0f44` · **Baseline (`B1`):** `a05642be2841c967ec996103fa575c1e0a352660` · **Code commits (`src/`/`tests/`):** `5557dbc`, `e2e8de7`, `5370d89` (Stage-1 `#367`), `7038926` (Stage-2 `#377`), `2693395` (Stage-2 R2 `#383`), `cdb3b6c` (`sp4-2: close Stage-2 Codex R3 user_correction kind promotion + test minor`)

---

## 1. Summary of Deliverables

1. **`I2-OS-01` OS-Boundary Extraction (`59 OsBoundaryViolation` -> `0`):**
   - Moved OS-specific checks and Win32/POSIX primitives (`ctypes`, `msvcrt`, `sys.platform`, `os.name`, `tempfile.gettempdir*`, `platform`, etc.) out of `src/superbrain/adapters/harness/{_bounded_pipe.py,_env_isolation.py,_process_identity.py,_process_tree.py,_profile_binding.py,_scratch_win32.py,_win32_job.py,review_profile.py}` into `src/superbrain/adapters/os/{_o9_platform.py,_o9_process_identity.py,_o9_scratch_win32.py,_o9_win32_job.py}` while keeping all `src/**/*.py <= 600` LOC and `lint-imports` layer contracts intact.
   - Refreshed all three live O9 host probe receipts in [sp4-0-receipts/](sp4-0-receipts/) on `CODE_SHA=cdb3b6c` (`build_digest = sha256:27f24ef48a2c8230fd40912e619bf5d4c017816d1ab4772ad5cebb6930b0bfc9`): `claude-openrouter` (`rcpt-sp4-o9-claude-openrouter-41f82299`, **`7/7 verified`**), `fixture` (`rcpt-sp4-o9-fixture-774fc5d1`, **`7/7 verified`**), and `codex-cli` (`rcpt-sp4-o9-codex-cli-b5baaa86`, **`3/7 unsupported`**, `tool_restriction=shell_tool_executed`), recorded in [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md).
2. **Combined-Pytest `python -I` `.pyc` Verification (`tests/integration/test_sp4_review_host_profile.py`):**
   - Updated `_admit_collected_sibling_superbrain_modules` / `_verify_cached_pyc_fresh` so when another test in the same `pytest` process (e.g. `tests/storage/test_sp3_skill_restore.py` spawning `python -I`) compiles or recompiles a `.pyc` for an already-admitted `superbrain.*` module, `_verify_cached_pyc_fresh` validates the `.pyc` bytecode/header/code parity against `_IMPORTED_CODE_SHAS` before accepting it, while failing closed on unverified/tampered `.pyc` or source drift and leaving standalone `scripts/probe_o9_hosts.py` strict.
   - Combined execution of `tests/storage/test_sp3_skill_restore.py` + `tests/integration/test_sp4_review_host_profile.py` in a single `pytest` process passes (`141 passed, 1 skipped`).
3. **SP4-2 Real Provenance, Prompt/Output v1 & Worker Wiring (`tests/integration/test_sp4_review_input.py`, `SP4_REVIEW_INPUT_SCOPE = "runtime"`):**
   - Wired `SkillReviewService`, `SkillReviewStoreAdapter`, `PolicyStore`, `GuardedReviewRunner`, `default_review_profile_resolver`, `build_default_skill_review_service`, `run_daemon_review_scan`, and `run_daemon_review_worker_step` across real SQLite stores and `daemon_entry.py` composition.
   - Enforced real provenance rehydration (`load_task_provenance`, `TaskProvenanceSnapshot`), canonical ordering (`canonical_event_order_key`), `sent_to_recipient` + `completed_model_call_id` binding, target/approved-new-recipient checks (`NewRecipientApprovalRecord`), `skill_review_prompt_v1` (`REVIEW_PROMPT_VERSION`, `<= 32_768` UTF-8 bytes `MAX_REVIEW_PROMPT_BYTES`), internal-metadata token suppression (`_item_internal_tokens`, `_live_internal_tokens`, `_content_carries_internal_ref`), all exclusion gates (`local_only_exposure`, `unknown_exposure`, `source_expired`, `source_quarantined`, `source_tombstoned`, `read_acl_denied`, `recipient_mismatch_unapproved`, `wrong_binding`, `cross_session_event`, etc.), and pre-send + retry reverification (`prepare_review_job` -> `recheck_before_send` right before `reserve_provider_invocation_and_quota` so mid-flight drift aborts with `spawned=False`, `0` spawns, and `0` rows inserted into `p_provider_invocations_state`).
   - Added strict `parse_review_output_v1` (`MAX_REVIEW_OUTPUT_BYTES = 128 * 1024`, rejecting `NaN`/`Infinity`, extra keys, `adopt != False`, invalid/negative `cost_usd`): `no_candidate` commits `succeeded_no_candidate` + durable `(task_id, binding)` marker with `result_ref=None`; parse errors finalize as `cancelled`/`discarded` (`parse_error`) retaining reservation accounting (`spawned=True`).
4. **SP4-3 Transactional Commit, Settlement, Two-Store Restore & `prepare_task` Fallback (`tests/integration/test_sp4_review_commit_restore.py`):**
   - Implemented real transactional commit (`prepare_candidate_commit_payload` in `_skill_review_commit_prep.py` + `tx_commit_review_candidate` in `_skill_review_commit.py`): commits `draft` or `patch` linked to repo `Evidence`, `Episode`, and `project`-scoped `SkillRevision` without creating `ChangeProposal`, `SkillActivationGrant`, pins, or `owner` default changes; runs `PrivacyFilter` prior to commit (`privacy_filter_rejected` while retaining accounting), aborts conflicting mid-job commits (`agent_already_submitted_skill`, `binding_mismatch`, `session_reopened`, `blocked_by_policy`, `flag_disabled`, `marker_superseded`), and enforces shared lease/epoch/result-ref/settlement verification (`prepare_window_terminal_settlement_and_check_fences`) on terminal commit retries.
   - Enforced zero-spawn vs spawned accounting invariants (`is_nonzero_decimal_cost`, `require_utc_day` in `_policy_skill_review_schema.py`, `settle_skill_review_invocation` in `_policy_skill_review.py`, `finish_review_window_and_settle` + `reconcile_pending_review_settlements` in `_skill_review_lifecycle.py`, and `execute_review_job_op` pre-spawn `CAPABILITY_UNAVAILABLE` handling in `_skill_review_exec.py`), including UTC midnight rollover, `outcome_unknown`, configured daily limit (`20`) vs fail-closed unconfigured (`0`), and policy-lock enforcement.
   - Verified two-store restore (`SkillReviewRestoreStageHook` in `_skill_review_restore.py` + `SkillReviewPolicyRestoreStageHook` in `_policy_skill_review_restore.py`) in `test_sp4_3_commit_and_two_store_restore`, `test_sp4_3_history_unknown_and_accounting_lock`, and `test_sp4_3_recipient_approval_revocation_survives_policy_restore_and_missing_live` (carrying forward `revoked = 1`/`approved = 0` recipient approval tombstones across normal and chained restores and revoking staged approvals fail-closed when live `policy.db` is missing/corrupt).
   - Implemented `prepare_task` fallback (`query_prepare_task_seam`, `query_checkout_pending_seam_candidates`, `build_skill_review_fallback`, `_handoff_render.py`) with strict principal/checkout/multi-session isolation (`test_sp4_3_prepare_task_latency_budget_and_blocked_fallback`, `test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation`, §20 cases `90`, `98`, `108`).

---

## 2. Owned Surface Inventory (`a05642be..cdb3b6c`, All `src/` `<= 600` LOC)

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
| [src/superbrain/application/_skill_review_mcp.py](../../src/superbrain/application/_skill_review_mcp.py) | 424 | `sha256:a3463723d48ddb5a20fa81a9fee5a8bb71ab64826491b0eea60d7756d60dc011` |
| [src/superbrain/application/_skill_review_preflight.py](../../src/superbrain/application/_skill_review_preflight.py) | 470 | `sha256:efc603dec05de1c6c7e9e530a2ff582742fd9bb346786bdeb3d8d8437c723f6a` |
| [src/superbrain/application/skill_review.py](../../src/superbrain/application/skill_review.py) | 597 | `sha256:3f6dd99ec411fb759e9d799ceb98fd036eb35c498d4d10339e70ef862ff30b8e` |
| [src/superbrain/composition/_daemon_handoff_factory.py](../../src/superbrain/composition/_daemon_handoff_factory.py) | 429 | `sha256:a1b0f192ae3923056b03518c447be110f6229679352251f6ae5b3e74c1b15152` |
| [src/superbrain/composition/daemon_entry.py](../../src/superbrain/composition/daemon_entry.py) | 569 | `sha256:ca4762042192cee68e21d7adf3e051979f75b4b8ed3399dd1b5f25d741ff2aa9` |
| [src/superbrain/domain/improvement/__init__.py](../../src/superbrain/domain/improvement/__init__.py) | 75 | `sha256:b4d105fbff67c2575deec53402c1859f89336a148b6230b56c6c15f4e525e0f7` |
| [src/superbrain/domain/improvement/_review_models.py](../../src/superbrain/domain/improvement/_review_models.py) | 497 | `sha256:d7fa7c2c619883e0fe9beb1e2df1adb3f650f695b85d65b0db8cca642557ea8a` |
| [src/superbrain/domain/improvement/admission.py](../../src/superbrain/domain/improvement/admission.py) | 102 | `sha256:b2f656fb89a072e0db8d8ab330aa840d4703f959d4523a7656b7008e6bc954ee` |
| [src/superbrain/domain/improvement/review_input.py](../../src/superbrain/domain/improvement/review_input.py) | 595 | `sha256:c2956f83b110467d1873dd09b4126bc13abfacf81d9c1d821c00a1eaf7756953` |
| [src/superbrain/domain/improvement/review_output.py](../../src/superbrain/domain/improvement/review_output.py) | 204 | `sha256:b5ac113a4499e17c525760dd643fcfaebf756d464128d41c15a9e8724d378847` |
| [src/superbrain/ports/_skill_review_store.py](../../src/superbrain/ports/_skill_review_store.py) | 534 | `sha256:a57cf235b0d2ecb5481a0d32dbeee2c212347b62f699a1af368ae5bf9be3c48f` |
| [src/superbrain/storage/_policy_skill_review.py](../../src/superbrain/storage/_policy_skill_review.py) | 580 | `sha256:af6b77bb272ffd491300a53e5d7f59feab16099d3aadd664abe6d4dffd08a66b` |
| [src/superbrain/storage/_policy_skill_review_restore.py](../../src/superbrain/storage/_policy_skill_review_restore.py) | 594 | `sha256:230a9b875d6da6e1ecdbd4d41c24d47692c64fd128eb4a09bb8d11af1efb5efe` |
| [src/superbrain/storage/_policy_skill_review_schema.py](../../src/superbrain/storage/_policy_skill_review_schema.py) | 413 | `sha256:d6dc3427aac08ef1d31081074b05a359eb84a8c04eb50b22abd1a5c76d087749` |
| [src/superbrain/storage/_skill_review_commit.py](../../src/superbrain/storage/_skill_review_commit.py) | 260 | `sha256:e6dab95646ff32706198ab27f342e812628af332b3e6e6f0f85c10150bcbf360` |
| [src/superbrain/storage/_skill_review_provenance.py](../../src/superbrain/storage/_skill_review_provenance.py) | 577 | `sha256:8bf97548d74757bcbc384141c5df91756740a584e05cd4727425a6e8681b92cd` |
| [src/superbrain/storage/_skill_review_seam.py](../../src/superbrain/storage/_skill_review_seam.py) | 184 | `sha256:d2bec849a3e243853e1daf630ed93d2620809e2893d9a0d55a5946ed8a0a1e1b` |
| [src/superbrain/storage/_skill_review_store.py](../../src/superbrain/storage/_skill_review_store.py) | 575 | `sha256:bab10d40ee0d5c61069a8381f2749c6879dcb76ae70cd185ec26dcc7a7a8521a` |
| [src/superbrain/storage/_skill_review_tx.py](../../src/superbrain/storage/_skill_review_tx.py) | 534 | `sha256:c8d4048412b32d5d029bf879ad6627635675e79847c6a0dfd64bdb231c95b4a4` |
| [src/superbrain/storage/skill_review.py](../../src/superbrain/storage/skill_review.py) | 341 | `sha256:2845ad72138e245fec36b4c1104b20b90efbe340286d7de32b9974f4ca1b8fc9` |
| [tests/integration/test_sp4_review_commit_restore.py](../../tests/integration/test_sp4_review_commit_restore.py) | 2656 | `sha256:73eb0746a65ae39fa43b705cf2afb89b864f85bd673caad0a741d04164aa5232` |
| [tests/integration/test_sp4_review_host_profile.py](../../tests/integration/test_sp4_review_host_profile.py) | 14381 | `sha256:e042f2eb54c7934f60145df3288e4a0ee813c8f96d5b003f1b93ac262ec32ad2` |
| [tests/integration/test_sp4_review_input.py](../../tests/integration/test_sp4_review_input.py) | 5018 | `sha256:3d1fd2f7085e78eaa2c0f1df1a2c72c4cfc01f5873eb9aa2868402a6c0a44b8a` |
| [tests/support/sp4_review_input_fixtures.py](../../tests/support/sp4_review_input_fixtures.py) | 828 | `sha256:fc3204e7659c826d24fb398a85afc6ee969d02581699d2587b24b26ab8e3ae37` |

---

## 3. Observed RED -> GREEN Receipts

1. **Combined-Pytest `python -I` `.pyc` Recompile Failure -> Fix:**
   - **RED:** Running `tests/storage/test_sp3_skill_restore.py` alongside `tests/integration/test_sp4_review_host_profile.py` in a single `pytest` process produced **`11 failed`** on `test_s2_r9_f2`..`test_s2_r20_f1` because `test_sp3_skill_restore.py` spawned `python -I` writing fresh `.pyc` bytecode mid-process when pre-test `.pyc` already existed (`pyc_sha != pre_pyc`).
   - **GREEN:** Verified recompiled `.pyc` parity against `_IMPORTED_CODE_SHAS` via `_verify_cached_pyc_fresh` -> `141 passed, 1 skipped in 213.07s` (`1` OS symlink skip).
2. **SP4-3 Zero-Spawn Quota Release & General Policy-Lock Pre-Spawn Handling -> Fix:**
   - **RED:** Pre-send blocked exits (`spawned=False, counted=False`) previously left `"0"` non-unknown settled cost in `p_provider_invocations_state` or let general `accounting_locks` `BrainError(CAPABILITY_UNAVAILABLE)` escape before cleanup/fallback.
   - **GREEN:** Fixed via `is_nonzero_decimal_cost` + `require_utc_day` (`_policy_skill_review_schema.py`), `settle_skill_review_invocation` (`_policy_skill_review.py`), `has_prov_charge` ignoring `"0"` (`_skill_review_lifecycle.py`), and `cost_usd="unknown"` + `CAPABILITY_UNAVAILABLE -> accounting_locked` catch (`_skill_review_exec.py`).
3. **SP4-2 Mid-Flight Policy Drift Pre-Send Gate Hardening (`e2e8de7`):**
   - **RED:** Initial mid-flight drift check failed (`1 failed, 19 passed in 2.88s`, `reason_code='no_qualifying_signal'`) before seeding `signal="error_fixed"` and toggling `post_session_review_enabled=False` on the 2nd `load_task_provenance` call right before `recheck_before_send`.
   - **GREEN:** `tests/integration/test_sp4_review_input.py` -> `20 passed`, asserting `prov_calls["n"] == 2`, `res_mid.spawned is False`, `res_mid.reason_code == "blocked_by_policy"`, `res_mid.fallback is not None`, and `SELECT COUNT(*) FROM p_provider_invocations_state WHERE job_id = ? == 0`.
4. **Stage-1 `#367` Findings `1`–`3` Reproduction -> Remediation (`5370d89`):**
   - **RED (`task-1673` against `5e429fb` unchanged product code):** `3 failed, 5 passed in 11.13s` — Finding 1 failed at `has_source_read_acl(..., other_cred event)` returning `True` instead of `False`; Finding 2 failed at `find_skill_review_recipient_approval(...)` returning `NewRecipientApprovalRecord(approval_id='appr-f2-a1', ..., revoked=False)` instead of `None` after `restore_policy`; Finding 3 failed at `assert tuple(replay_eids) == tuple(out.evidence_ids)` (`() != (...)`) before fence/settlement checks.
   - **GREEN (`task-1799` / `task-1824`):** `tests/integration/test_sp4_review_commit_restore.py` -> `8 passed in 13.56s`.
5. **Stage-2 `#377` Findings `1`–`5` + Minor `1` Reproduction -> Remediation (`7038926`):**
   - **RED (against `7474b1a` unchanged product code):** `5 failed, 28 deselected in 1.86s` — F5 `parse_review_output_v1` raised `RecursionError: Stack overflow (used 1952 kB)` on 90 KiB nested JSON (`depth=15000`); F1 emitted forged/unmatched `OBSERVED_HANDOFF_ITEM`s (`assert 6 == 4`); F2 `default_review_profile_resolver` accepted failed O9 probe receipt (`TOOL_RESTRICTION`) before probing; F3 `set_skill_review_recipient_approval` silently retargeted `approval_id` (`DID NOT RAISE BrainError`); F4 `query_prepare_task_seam` emitted `seam` triggered by ACL-unreadable `error_fixed` event.
   - **GREEN (`task-2105` / `task-2171`):** All static checks + `tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py` -> `33 passed in 14.97s`; full 19-file Py `3.14.3` suite -> `847 passed, 1 skipped in 264.77s`.
6. **Stage-2 R2 `#383` Findings `1`–`3` + Test Minors Reproduction -> Remediation (`2693395`):**
   - **RED (against `7038926` unchanged product code):** `3 failed, 2 passed, 28 deselected in 2.50s` — F1 (`test_sp4_2_stage2_observed_handoff_bound_fail_closed`): `AssertionError: assert 5 == 4` (exposed `command_exit` event containing `"text": "FORGED_COMMAND_TEXT_INJECTION"` projected as `user_message`); F2 (`test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal`): `Failed: DID NOT RAISE BrainError` (`appr-post-bkp` active post-backup binding dropped on restore allowing retargeting); F3 (`test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2`): `assert (None is not None)` (`evt-pend-unreadable` in `cand.exposed_events` zeroed `readable_pending_refs`).
   - **GREEN (`task-2254` / `task-2280` / `task-2296`):** Static checks clean + `33 passed in 20.78s`; 12-file suite -> `793 passed, 1 skipped in 333.68s` (Py `3.14.3`) and `793 passed, 1 skipped in 500.19s` (Py `3.11.9`).
7. **Stage-2 R3 `#392` Finding `#1` + Test Minor Reproduction -> Remediation (`cdb3b6c`):**
   - **RED (against `2693395` unchanged product code):** `1 failed, 1 passed, 31 deselected in 1.76s` — `test_sp4_2_stage2_observed_handoff_bound_fail_closed` failed (`AssertionError: assert 5 == 4`) because `["user_correction", e_plain_usr, d_plain_usr]` promoted an ordinary `summary_kind="user"` event to `"user_correction"` via `obs_summary`'s label.
   - **GREEN (`task-2339` / `task-2384` / `task-2391`):** Static checks clean + `33 passed in 16.46s`; 12-file suite -> `793 passed, 1 skipped in 233.71s` (Py `3.14.3`) and `793 passed, 1 skipped in 305.08s` (Py `3.11.9`).

---

## 4. Isolated Single-Fault Behavioral Mutations (`23/23 KILLED` on `cdb3b6c`)

Executed in isolated temporary workspace copies (`PYTHONDONTWRITEBYTECODE=1`, `superbrain.__file__` verified inside each mutated copy):

| # | Mutant | Single Fault Injected | Target Test | Observed Kill Receipt |
|---|---|---|---|---|
| `M1` | `M1_skip_presend_recheck` | Bypassed `if not pre_gate.allowed_to_send:` in `_skill_review_exec.py` | `test_sp4_2_runtime_pre_send_and_retry_reverification_and_case88_89` | `rc=1`: `assert (1 == 0)` on `p_provider_invocations_state` |
| `M2` | `M2_allow_adopt_true` | Bypassed `if adopt_val is not False:` in `review_output.py` | `test_sp4_2_runtime_provenance_prompt_output_v1_and_no_candidate_marker` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M3` | `M3_no_candidate_non_null_result_ref` | Passed non-null `SkillRef` on `no_candidate` in `_skill_review_exec.py` | `test_sp4_3_commit_and_two_store_restore` | `rc=1`: `AssertionError` (`result_ref` non-`None`) |
| `M4` | `M4_leak_material_refs_blocked_by_policy` | Emitted `"material_refs"` on `blocked_by_policy` in `_skill_review_lifecycle.py` | `test_sp4_3_prepare_task_latency_budget_and_blocked_fallback` | `rc=1`: `AssertionError` (`'material_refs' not in ...`) |
| `M5` | `M5_skip_admit_sibling_pyc_verify` | Dropped `verified_candidates.append(pyc_cand)` in `test_sp4_review_host_profile.py` | `test_s2_r21_f1_clean_import_no_pyc_self_sabotage_and_fixture_guard` | `rc=1`: `AssertionError: probe_o9_hosts leaked sys.dont_write_bytecode=True` |
| `M6` | `M6_commit_skip_agent_submitted_guard` | Ignored `agent_already_submitted_skill` in `_skill_review_store.py` | `test_sp4_3_concurrent_commit_conflicts_w2_and_accounting_settlement` | `rc=1`: `AssertionError` (`succeeded_draft` vs `discarded`) |
| `M7` | `M7_zero_spawn_burns_quota_nonzero_cost` | Passed `cost_usd="0.01"` on `spawned=False` in `_skill_review_exec.py` | `test_sp4_3_concurrent_commit_conflicts_w2_and_accounting_settlement` | `rc=1`: `AssertionError` (`1 != 0` quota burned) |
| `M8` | `M8_acl_ignore_capture_principal_id` | Ignored `capture_events.principal_id` in `has_source_read_acl` (`_skill_review_provenance.py`) | `test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation` | `rc=1`: `AssertionError` (`has_source_read_acl` returned `True`) |
| `M9` | `M9_seam_allow_unreadable_blocked_by_policy` | Bypassed `if not readable_exposed and not readable_pending_refs:` (`_skill_review_mcp.py`) | `test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation` | `rc=1`: `AssertionError: assert 'skill_review_pending' not in ...` |
| `M10` | `M10_seam_ambiguous_multisession_first` | Picked first `sorted(srefs)` instead of `len(srefs) == 1` (`_skill_review_seam.py`) | `test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation` | `rc=1`: `assert False` (`t_ambig` returned) |
| `M11` | `M11_restore_skip_recipient_revocation_carry_forward` | Skipped `carry_forward_recipient_approvals` (`_policy_skill_review_restore.py`) | `test_sp4_3_recipient_approval_revocation_survives_policy_restore_and_missing_live` | `rc=1`: `AssertionError` (revoked `appr-f2-a1` resurrected) |
| `M12` | `M12_restore_skip_missing_live_recipient_revoke` | Skipped `revoke_all_staged_recipient_approvals` when live DB missing (`_policy_skill_review_restore.py`) | `test_sp4_3_recipient_approval_revocation_survives_policy_restore_and_missing_live` | `rc=1`: `AssertionError` (unverified approval active) |
| `M13` | `M13_commit_terminal_retry_skip_fence_check` | Returned `(win, win.result_ref, ())` bypassing fences (`_skill_review_commit.py`) | `test_sp4_3_tx_commit_terminal_retry_fences_result_and_settlement` | `rc=1`: `AssertionError` (`ev_ids` mismatch) |
| `M14` | `M14_commit_retry_skip_settlement_check` | Accepted `win.status == window_status and win.result_ref == result_ref` skipping `matches_terminal_retry` (`_skill_review_tx.py`) | `test_sp4_3_tx_commit_terminal_retry_fences_result_and_settlement` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M15` | `M15_observed_handoff_from_task_summary` | Pulled `command_exit` projection from task-wide `obs_summary["test_runs"]` instead of `b_row` (`_skill_review_provenance.py`) | `test_sp4_2_stage2_observed_handoff_bound_fail_closed` | `rc=1`: `AssertionError: assert b'SECRET_FORGED_TEST_RUN' not in ...` |
| `M16` | `M16_resolver_probe_before_o9_verify` | Bypassed `if verdict.state is not ReviewProfileState.VERIFIED:` in `default_review_profile_resolver` (`_daemon_handoff_factory.py`) | `test_sp4_2_stage2_profile_resolver_authorizes_before_probe_and_skips_prepare_task_probe` | `rc=1`: `AssertionError` (failed-probe receipt returned) |
| `M17` | `M17_approval_skip_retarget_check` | Bypassed immutable `existing_key != incoming_key` check in `upsert_skill_review_recipient_approval` (`_policy_skill_review_schema.py`) | `test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M18` | `M18_seam_w2_signal_over_unfiltered_events` | Evaluated W1 signal over unfiltered `cand.exposed_events` instead of `readable_exposed` (`_skill_review_mcp.py`) | `test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2` | `rc=1`: `AssertionError` (unreadable `error_fixed` qualified `seam`) |
| `M19` | `M19_review_output_allow_dup_keys` | Set `object_pairs_hook=None` in `parse_review_output_v1` (`review_output.py`) | `test_sp4_2_stage2_json_depth_and_duplicate_keys_fail_closed` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M20` | `M20_observed_handoff_skip_b_kind_check` | Bypassed `b_kind not in ("user", "user_message", "user_correction")` check (`_skill_review_provenance.py`) | `test_sp4_2_stage2_observed_handoff_bound_fail_closed` | `rc=1`: `AssertionError: assert 5 == 4` |
| `M21` | `M21_restore_drop_active_approval_binding` | Skipped carrying forward `live_rev == 0 and live_app == 1` rows when `staged is None` (`_policy_skill_review_schema.py`) | `test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal` | `rc=1`: `Failed: DID NOT RAISE BrainError` |
| `M22` | `M22_seam_unreadable_zeros_pending_refs` | Restored `or cand.exposed_events` in `readable_pending_refs` check (`_skill_review_mcp.py`) | `test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2` | `rc=1`: `assert (None is not None)` |
| `M23` | `M23_observed_handoff_allow_user_to_correction_promo` | Bypassed `if norm == "user_correction" and b_kind != "user_correction":` (`_skill_review_provenance.py`) | `test_sp4_2_stage2_observed_handoff_bound_fail_closed` | `rc=1`: `AssertionError: assert 5 == 4` |

---

## 5. Dual-Python & Static Gate Verification Matrix (`cdb3b6c`)

| Check | Command Scope | Result |
|---|---|---|
| `src/**/*.py <= 600` LOC | All Python files under `src/` | Exit `0` (`OVER_600: []`) |
| Ruff lint | `uv run ruff check src tests scripts` | Exit `0` (`All checks passed!`) |
| Import-linter | `uv run lint-imports` | Exit `0` (`Analyzed 346 files, 2418 dependencies. Contracts: 2 kept, 0 broken.`) |
| Mypy strict | `uv run mypy src tests scripts` | Exit `0` (`Success: no issues found in 649 source files`) |
| SP4-2 & SP4-3 runtime suites | `uv run pytest -q tests/integration/test_sp4_review_input.py tests/integration/test_sp4_review_commit_restore.py` | Exit `0` (`33 passed in 16.46s`) |
| Dual-Py `3.14.3` 12-file suite | `test_imports`, `test_remediation_i2_os01` (arch & storage), `test_t9_ci_seal`, `test_policy_accounting`, `test_handoff_restore_and_epochs`, `test_sp3_skill_restore`, `test_sp4_review_{admission,commit_restore,host_profile,input}`, `test_sp4_skill_promotion` | Exit `0` (`793 passed, 1 skipped in 233.71s`; skip is OS symlink unavailable on non-CI Windows) |
| Dual-Py `3.11.9` parity (same 12 files) | `venv311` (`3.11.9`), cleared `cpython-311` `.pyc`, fresh `PYTHONPYCACHEPREFIX`, `PYTHONPATH=<ws>\src;<ws>` | Exit `0` (`793 passed, 1 skipped in 305.08s`; identical parity with Py `3.14.3`) |
| Prior full 19-file Py `3.14.3`/`3.11.9` (`7038926`) | 19-file restore/migration/SP4 suite | Py `3.14.3`: `847 passed, 1 skipped`; Py `3.11.9`: `845 passed, 1 skipped, 2 errors` (external `venv311` missing `hatchling` for `inc2_installed_env`) |

---

## 6. Stage-1 `#367` 3-Part Fix Notes (`5370d89`)

### Finding `#1` `[Important]` — Principal, Checkout, ACL & Unambiguous Session Isolation in `prepare_task`

1. **Invariant:** Checkout fallback discovery and source read-ACL checks must enforce ownership by the calling principal, exact `(owner_id, repo_id, checkout_id)` binding, a single unambiguous `session_ref`, and non-empty ACL-readable source material before returning any pending review marker or seam metadata.
2. **Sibling sweep:** Checked `query_prepare_task_seam` (`src/superbrain/application/_skill_review_mcp.py`), `query_checkout_pending_seam_candidates` (`src/superbrain/storage/_skill_review_seam.py`), `has_source_read_acl` (`src/superbrain/storage/_skill_review_provenance.py`), `resolve_task_session_binding` & `list_pending_auto_review_tasks` (`src/superbrain/storage/_skill_review_store.py`), `SkillReviewStorePort` & `SkillReviewStoreAdapter` (`src/superbrain/ports/_skill_review_store.py`, `src/superbrain/storage/skill_review.py`), `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`, confirmed to check full `binding` and `marker` 5-tuples against `principal.principal_id` & `checkout_id`), and `run_automatic_review_scan` (`src/superbrain/application/_skill_review_mcp.py`, delegates to `trigger_post_session_review` with session's principal).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: all discovery, ACL, and binding checks run on read-only snapshots without writing store or policy state. |
| 2. Restore, rollback and migration rewind state | `holds` | Markers, tasks, sessions, and `capture_events` retain their authoritative `(owner_id, repo_id, checkout_id, session_ref, principal_id)` columns across restores and migrations. |
| 3. Old binaries, old data, version fences | `holds` | Queries guard with `has_table(...)` and handle `holder_session_ref IS NULL` / `holder_principal IS NULL` legacy task rows cleanly without failing open. |
| 4. Every path to the same invariant | `fixed here` | Fixed session-ambiguity `LIMIT 1` in both `resolve_task_session_binding` and `list_pending_auto_review_tasks` alongside `query_checkout_pending_seam_candidates`; unified `query_prepare_task_seam` marker/candidate/ACL gating with `preflight_review`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Scoped `tasks ... ORDER BY updated_at DESC LIMIT 32` by `holder_principal` when `principal_id` is supplied so another principal's burst cannot evict the caller's tasks past `LIMIT 32`. |
| 6. Authority, identity and scope | `fixed here` | `has_source_read_acl` now verifies `(repo_id, checkout_id, principal_id)` on `capture_events` (`not rows` fails closed); `query_prepare_task_seam` checks `marker.(owner_id, repo_id, checkout_id, principal_id)` and `cand.principal_id`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Ambiguous `session_task_events` (`distinct session_ref != 1` when `holder_session_ref IS NULL`) and empty `readable_exposed`/`readable_pending_refs` (including `manual_submission=False`) all fail closed (`None` / skip). |
| 8. What actually left, and to whom | `fixed here` | Prevents `prepare_task` from leaking sibling principals' `task_id`, cross-checkout markers, or `skill_review_pending` for unreadable tasks, while preserving `material_refs` omission when `blocked_by_policy`. |
| 9. The world outside the daemon | `not applicable` | Reason: operates strictly on committed SQLite `store.db` / `policy.db` records inside the verified workspace scope. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation` (covering newer cross-principal tasks, unreadable `exposed_events` + `pending_row`, cross-checkout/principal markers, ambiguous multi-session tasks, and positive twins); mutants `M8`, `M9`, `M10` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches locked §19 #2/#3 and §20 cases `90`, `98`, `108` across this note and `docs/notes/2026-12-07-sp4-decisions-locked.md`. |

---

### Finding `#2` `[Important]` — Durable `skill_review_recipient_approvals` Revocation Carry-Forward & Fail-Closed Restore

1. **Invariant:** Restoring an authorization database backup must never drop prior revocation or disapproval tombstones and must invalidate unverified pre-backup recipient approvals whenever live authorization state cannot be read.
2. **Sibling sweep:** Checked `SkillReviewPolicyRestoreStageHook.on_stage_policy` (`src/superbrain/storage/_policy_skill_review_restore.py`), `carry_forward_recipient_approvals`, `revoke_all_staged_recipient_approvals`, & `apply_policy_v11` (`src/superbrain/storage/_policy_skill_review_schema.py`), `set_skill_review_recipient_approval`, `revoke_skill_review_recipient_approval`, & `find_skill_review_recipient_approval` (`src/superbrain/storage/_policy_skill_review.py`), `stage_policy_restore_effects` & `_carry_forward_from_live` (`src/superbrain/storage/_policy_restore.py`), `SkillPolicyRestoreStageHook` (`src/superbrain/storage/_policy_skills.py`, already carries forward `skill_revocations` and fails closed on missing/corrupt live policy DB), and `SkillReviewRestoreStageHook` (`src/superbrain/storage/_skill_review_restore.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | All revocation carry-forward and fail-closed invalidations run inside `restore_policy`'s single `BEGIN IMMEDIATE ... COMMIT` staged transaction prior to flush and atomic swap. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Upserts `revoked = 1 OR approved = 0` rows from `live_policy_db.skill_review_recipient_approvals` into `staged_policy_db` (even if backup lacked rows/table), surviving first and chained restores (`B0 -> B1`). |
| 3. Old binaries, old data, version fences | `fixed here` | `_ensure_recipient_approvals_table(staged_policy_db)` ensures older v11 backups lacking `skill_review_recipient_approvals` still retain live revocation tombstones after restore. |
| 4. Every path to the same invariant | `fixed here` | Covers normal readable `live_policy_db`, missing `live_policy_db`, corrupt/symlink `live_policy_db` (`BrainError`/`DatabaseError`), chained restores, and both `approved = 0` and `revoked = 1` toggles. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `restore_policy` executes offline under an exclusive maintenance `WriterLease` with runtime policy handles closed. |
| 6. Authority, identity and scope | `fixed here` | `set_skill_review_recipient_approval` also refuses un-revoking an already-revoked `approval_id` (`REVISION_CONFLICT`), keeping revocation tombstones monotonic per approval identity. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Missing or corrupt `live_policy_db` calls `revoke_all_staged_recipient_approvals`, marking all unverified staged `skill_review_recipient_approvals` rows `revoked = 1`. |
| 8. What actually left, and to whom | `holds` | `find_skill_review_recipient_approval` returns `None` for any carried-forward or fail-closed invalidated approval, blocking new-recipient prompt egress (`no_valid_recipient`, `0` spawns). |
| 9. The world outside the daemon | `holds` | `open_readonly(live_policy_db)` enforces symlink/reparse checks; any OS/DB tampering on live `policy.db` traps into the corrupt-live fail-closed invalidation path. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_sp4_3_recipient_approval_revocation_survives_policy_restore_and_missing_live` (normal, chained `B0 -> B1`, missing `live_policy_db`, and positive new-`approval_id` twin); mutants `M11` & `M12` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns with policy-restore non-resurrection guarantees across `docs/notes/2026-12-07-sp4-1-admission.md` and `docs/notes/2026-12-07-sp4-decisions-locked.md`. |

---

### Finding `#3` `[Important]` — `tx_commit_review_candidate` Shared Terminal-Retry Fence, Result-Ref & Settlement Verification

1. **Invariant:** Every terminal window commit or completion retry must verify caller lease/writer-epoch parity, predicted result reference equality, and canonical settlement metadata through one shared transaction guard before returning idempotent success.
2. **Sibling sweep:** Checked `tx_commit_review_candidate` (`src/superbrain/storage/_skill_review_commit.py`), `prepare_window_terminal_settlement_and_check_fences` & `tx_finish_review_window` (`src/superbrain/storage/_skill_review_tx.py`), `matches_terminal_retry` & `settlement_matches` (`src/superbrain/storage/_skill_review_store.py`), `execute_review_job_op` (`src/superbrain/application/_skill_review_exec.py`), and `finish_review_window_and_settle` (`src/superbrain/application/_skill_review_lifecycle.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Exact crash replay after `tx_commit_review_candidate` now verifies fences + settlement and returns `(win, win.result_ref, replay_eids)` using committed `episodes.evidence_ids_json` without duplicating `Episode` or `SkillRevision`. |
| 2. Restore, rollback and migration rewind state | `holds` | `prepare_window_terminal_settlement_and_check_fences` reads live `restore_epoch` via `read_restore_epoch` and rejects any `expected_writer_epoch < restore_ep` with `REVISION_CONFLICT`. |
| 3. Old binaries, old data, version fences | `holds` | Validates `settlement_json` canonical keys (`attempt`, `spawned`, `counted`, `cost_usd`, `req_status`, `req_job_state`, `req_reason`, `req_result`) already stored in `v14` `skill_review_windows`. |
| 4. Every path to the same invariant | `fixed here` | Extracted single helper `prepare_window_terminal_settlement_and_check_fences` in `_skill_review_tx.py` shared identically by both `tx_finish_review_window` and `tx_commit_review_candidate`, removing duplicated/divergent checks. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Enforces active `LEASED`/`RUNNING` lease parity before checking `existing_m` or `precond_fail` and on terminal retry, blocking stale writers and unleased callers cleanly (`REVISION_CONFLICT`). |
| 6. Authority, identity and scope | `holds` | Verifies predicted `SkillRef(skill_id, expected_revision_epoch, expected_revision, closure_digest)` against committed `win.result_ref` and `job_id` lease identity (`attempt`, `writer_epoch`, `lease_id`). |
| 7. Fail closed at limits and on the unknown | `fixed here` | Invalid `window_status` (`not in ("succeeded_draft", "succeeded_patch")`), missing job row, missing/null lease parity, or mismatched settlement/`result_ref` all fail closed (`INVALID_INPUT` / `REVISION_CONFLICT`). |
| 8. What actually left, and to whom | `not applicable` | Reason: transactional database guard enforcing terminal commit integrity without writing outbound prompt or log payloads. |
| 9. The world outside the daemon | `not applicable` | Reason: executes inside an exclusive SQLite kernel transaction over local store tables and `restore_epoch.json`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_sp4_3_tx_commit_terminal_retry_fences_result_and_settlement` (exact replay + stale epoch + `None`/wrong `lease_id`/wrong `attempt` + mismatched `cost_usd` + mismatched `skill_id`/`closure_digest`); mutants `M13` & `M14` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches terminal-retry idempotency and writer-epoch fencing rules across `docs/notes/2026-12-07-sp4-1-admission.md` and this document. |

---

## 7. Stage-2 `#377` 3-Part Fix Notes (`7038926`)

### Finding `#1` `[Important]` — `OBSERVED_HANDOFF_ITEM` Content Bound Strictly to Backing Event

1. **Invariant:** Every derived `OBSERVED_HANDOFF_ITEM` candidate emitted from task handoff summaries must derive its outbound content solely from the verified backing capture event whose recorded digest matches the referenced backing digest, never copying task-wide summary lists across events.
2. **Sibling sweep:** Checked `load_task_provenance` & `_sanitized_observed_item_content` (`src/superbrain/storage/_skill_review_provenance.py`), `extract_observed_summary` (`src/superbrain/domain/continuity/worker_rules.py`, upstream writer generating `(kind, event_id, payload_digest)` tuples), `_evaluate_candidate` (`src/superbrain/domain/improvement/review_input.py`, already checks `backing_content_digest == digest(b_row)` and `model_exchange.item_digest == b_dig`), and `handoff_revisions` agent-patch candidates (`load_task_provenance` emits them strictly as `LOCAL_ONLY` and excluded).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only SQLite/CAS provenance projection; writes no store or policy state. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore CAS summary blobs re-run the same strict `b_row.content_digest == b_dig` & `canonical_json(b_row.content) == b_dig` binding on hydration. |
| 3. Old binaries, old data, version fences | `fixed here` | Legacy/mismatched `items` entries or unrecognized summary kinds without verified backing fields return `None` and are skipped fail-closed. |
| 4. Every path to the same invariant | `fixed here` | Unified all summary kinds (`user_message`/`user_correction`, `command_exit`/`test_run`, `error`/`error_signature`, `file_changed`) in `_sanitized_observed_item_content(b_row, raw_kind)` over `b_row.content`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Reads `backing_index` inside a single read-only SQLite snapshot alongside `task_handoffs.observed_ref`. |
| 6. Authority, identity and scope | `holds` | `b_row` preserves the exact backing event's `owner_id`, `repo_id`, `checkout_id`, `source_segment`, and `declared_exposure`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Unrecognized `raw_kind`, missing `b_row`, non-mapping `content`, or digest mismatch (`b_row.content_digest != b_dig`) skip candidate emission cleanly. |
| 8. What actually left, and to whom | `fixed here` | Prevents unexposed `local_only` / forged `test_runs`, `user_corrections`, `error_signatures`, or `modified_files` entries in `obs_summary` from inheriting an exposed event's proof. |
| 9. The world outside the daemon | `not applicable` | Reason: operates strictly on local SQLite capture/handoff rows and CAS blobs with zero external process/network calls. |
| 10. Evidence and oracles | `fixed here` | RED (`assert 6 == 4`) -> GREEN via `test_sp4_2_stage2_observed_handoff_bound_fail_closed`; mutant `M15` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches prompt provenance & observed-handoff exclusion invariants in this document. |

### Finding `#2` `[Important]` (+ Minor `#2`) — Authorize O9 Receipt Before Host Probe & Skip Host Probe on `prepare_task`

1. **Invariant:** Runtime profile resolution must fully validate the O9 receipt (`schema_version`, `NATIVE` kind, checksum, registered observer channel, all 7 O9 probes passing, non-expired `observed_at`, and explicit trusted `accepted_build_digests`) via `verify_review_host_receipt` before touching host executables or spawning version probes, and `prepare_task` domain construction must never spawn `probe_installed_host_version`.
2. **Sibling sweep:** Checked `default_review_profile_resolver`, `resolve_accepted_build_digests`, `build_default_skill_review_service`, `build_default_handoff_domain`, `make_default_handoff_domain_factory`, `run_daemon_review_scan`, and `run_daemon_review_worker_step` (`src/superbrain/composition/_daemon_handoff_factory.py`), `daemon_entry.py` (`fallback_factory` wiring), `_daemon_restore.py` (`make_default_handoff_domain_factory` inherits non-spawning resolver), and Minor `#2`: `run_daemon_review_worker_step` is exported from `_daemon_handoff_factory.py` for Track B / `_daemon_session_work.py` integration (`_daemon_session_work.py` is outside Phase 2 Track A's Strictly Owned Surface and left untouched).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: stateless receipt resolution and domain factory construction; mutates no persistent state. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore daemon domain construction in `_daemon_restore.py` reuses `make_default_handoff_domain_factory` with `probe_host_version=False`. |
| 3. Old binaries, old data, version fences | `fixed here` | Enforces `accepted_build_digests` allowlist (`resolve_accepted_build_digests`, failing closed to empty set when unconfigured) and `DEFAULT_RECEIPT_MAX_AGE_S` age check in both `default_review_profile_resolver` and default `GuardedReviewRunner`. |
| 4. Every path to the same invariant | `fixed here` | Unifies receipt authorization on `verify_review_host_receipt`; separates non-spawning `build_default_handoff_domain`/`daemon_entry` `fallback_factory` (`probe_host_version=False`) from active scan/worker paths (`probe_host_version=True`). |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Removes subprocess `probe_installed_host_version` spawn latency from `prepare_task` (`make_default_handoff_domain_factory`), protecting the `<= 1.5s` budget even if a host CLI hangs. |
| 6. Authority, identity and scope | `fixed here` | Rejects `FIXTURE` receipts, rogue `observer_channel_id`, symlinked receipt/allowlist files, and untrusted `build_digest`s before probing or constructing `GuardedReviewRunner`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Missing/malformed JSON, duplicate JSON keys, missing allowlist, expired `observed_at`, or any failed O9 probe returns `None` (`0` host probes). |
| 8. What actually left, and to whom | `holds` | Prevents spawning/executing host binaries against unverified or untrusted receipts and preserves `GuardedReviewRunner` `accepted_build_digests` enforcement. |
| 9. The world outside the daemon | `fixed here` | Live O9 probes (`claude-openrouter` `7/7`, `fixture` `7/7`, `codex-cli` `3/7`) refreshed on `7038926`; host CLI version probe verified gated behind `verify_review_host_receipt`. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_sp4_2_stage2_profile_resolver_authorizes_before_probe_and_skips_prepare_task_probe`; mutant `M16` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `build_digest` and O9 receipt requirements across `docs/notes/2026-12-06-sp4-0-o9-cleanup-hardening.md` and this document. |

### Finding `#3` `[Important]` — Immutable Recipient Approval Binding & Active Restriction Carry-Forward on Restore

1. **Invariant:** A `skill_review_recipient_approvals` row identified by `approval_id` must have an immutable `(owner_id, repo_id, target_profile)` binding, monotonic restriction-only mutations (no un-revoke, re-approval, or expiry extension), and monotonic restriction/conflict-revocation carry-forward across `policy.db` restore.
2. **Sibling sweep:** Checked `upsert_skill_review_recipient_approval` & `carry_forward_recipient_approvals` (`src/superbrain/storage/_policy_skill_review_schema.py`), `set_skill_review_recipient_approval`, `revoke_skill_review_recipient_approval`, & `find_skill_review_recipient_approval` (`src/superbrain/storage/_policy_skill_review.py`), `SkillReviewPolicyRestoreStageHook` (`src/superbrain/storage/_policy_skill_review_restore.py`), and `review_input.py` (`_has_approved_new_recipient`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Upserts execute inside `self._immediate()` (`_policy_skill_review.py`); restore carry-forward executes atomically on `staged_policy_db` before swap. |
| 2. Restore, rollback and migration rewind state | `fixed here` | `carry_forward_recipient_approvals` scans all live rows, preserves shortened `expires_at` (`_earlier_expiry`), merges `revoked`/`approved=0`, and revokes fail-closed on `(owner_id, repo_id, target_profile)` mismatch vs staged backup. |
| 3. Old binaries, old data, version fences | `holds` | `_ensure_recipient_approvals_table` + `upsert_skill_review_recipient_approval` preserve compatibility with older backups while rejecting un-created active post-backup grants. |
| 4. Every path to the same invariant | `fixed here` | Enforces immutability + monotonicity on both live writes (`set_skill_review_recipient_approval`) and offline restore merges (`carry_forward_recipient_approvals`). |
| 5. Concurrency, shutdown and cutoffs | `holds` | Serialized under SQLite `_immediate()` write lock and maintenance restore lease. |
| 6. Authority, identity and scope | `fixed here` | Prevents mutating `owner_id`, `repo_id`, or `target_profile` digests or extending `expires_at` on an existing `approval_id` (`REVISION_CONFLICT`). |
| 7. Fail closed at limits and on the unknown | `fixed here` | Retarget mismatch between live `policy.db` and backup during restore sets `approved = 0, revoked = 1`; new post-backup active rows in live DB are not resurrected onto older backups. |
| 8. What actually left, and to whom | `holds` | Prevents expired or restricted recipient approvals from silently regaining eligibility for egress after rollback. |
| 9. The world outside the daemon | `not applicable` | Reason: pure SQLite policy DB persistence and backup restore hook logic; no external network or host process calls. |
| 10. Evidence and oracles | `fixed here` | RED (`DID NOT RAISE BrainError`) -> GREEN via `test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal`; mutant `M17` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Consistent with Stage-1 Finding `#2` policy-restore monotonicity notes in §6. |

### Finding `#4` `[Important]` — Evaluate W1/W2 Qualifying Signals Only on ACL-Readable Exposed Events in `prepare_task`

1. **Invariant:** `query_prepare_task_seam` must filter exposed events by session-binding and caller source-read ACL (`has_source_read_acl`) before testing W1 or W2 delta qualifying signals (`has_w2_qualifying_signal`), so unreadable events never qualify unrelated readable refs.
2. **Sibling sweep:** Checked `query_prepare_task_seam` & `run_automatic_review_scan` (`src/superbrain/application/_skill_review_mcp.py`), `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`, confirmed already evaluating `has_w2_qualifying_signal` after `has_source_read_acl` filtering), and `query_checkout_pending_seam_candidates` (`src/superbrain/storage/_skill_review_seam.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only `prepare_task` fallback discovery query; creates no jobs or pending rows. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore `prepare_task` queries re-evaluate live `has_source_read_acl` per event before `has_w2_qualifying_signal`. |
| 3. Old binaries, old data, version fences | `holds` | Uses `MAX_REVIEW_WINDOWS_PER_TASK` and `last_terminal_outcome == "discarded"` W2 delta gating after ACL filtering. |
| 4. Every path to the same invariant | `fixed here` | Aligns `query_prepare_task_seam` (`_skill_review_mcp.py`) with `preflight_review` (`_skill_review_preflight.py`) so both W1 and W2 signal checks inspect only `readable_exposed`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Pure in-memory post-filter over already-fetched checkout candidates adds zero extra DB queries to `prepare_task`'s `<= 1.5s` budget. |
| 6. Authority, identity and scope | `fixed here` | Unreadable `error_fixed` / `user_correction` events cannot trigger fallback prompts leaking existence/refs of readable non-signal events in W1 or W2. |
| 7. Fail closed at limits and on the unknown | `fixed here` | When `readable_exposed` and `readable_pending_refs` are empty or `delta_events` from `readable_exposed` lack qualifying signal, candidate is skipped. |
| 8. What actually left, and to whom | `fixed here` | Eliminates side-channel qualification via ACL-denied events in `SkillReviewSeam` emission. |
| 9. The world outside the daemon | `not applicable` | Reason: operates inside kernel `prepare_task` read path against local store/policy DBs only. |
| 10. Evidence and oracles | `fixed here` | RED -> GREEN via `test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2` (W1 + W2 denied + positive twin); mutant `M18` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns `query_prepare_task_seam` semantics across §6 Finding `#1` and this note. |

### Finding `#5` `[Important]` (+ Minor `#1`) — Reject Deeply Nested JSON (`RecursionError`) & Duplicate Keys in `parse_review_output_v1`

1. **Invariant:** `parse_review_output_v1` must reject malformed host output — including deeply nested JSON causing `RecursionError`, memory/int-limit exceptions, non-finite constants, and duplicate JSON object keys — with `BrainError(ErrorCode.INVALID_INPUT)` so workers settle deterministically as `discarded(parse_error)`.
2. **Sibling sweep:** Checked `parse_review_output_v1` (`src/superbrain/domain/improvement/review_output.py`), `strict_json_loads` (`src/superbrain/adapters/harness/_strict_json.py`, already handles `RecursionError` & duplicate keys), `default_review_profile_resolver` (`src/superbrain/composition/_daemon_handoff_factory.py`, switched to `strict_json_loads` + `Mapping` guard), and `_skill_review_exec.py` (`parse_review_output_v1` `BrainError` handler settling `parse_error` while retaining accounting).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Worker catches `BrainError` from `parse_review_output_v1` after runner return and settles `discarded(parse_error)` atomically (`spawned=True, counted=True`). |
| 2. Restore, rollback and migration rewind state | `not applicable` | Reason: pure stateless parser on ephemeral runner output bytes; restores never invoke `parse_review_output_v1`. |
| 3. Old binaries, old data, version fences | `holds` | Strictly pins `REVIEW_OUTPUT_VERSION = "skill_review_output_v1"` and `_TOP_LEVEL_KEYS` / `_DRAFT_KEYS` / `_PATCH_KEYS`. |
| 4. Every path to the same invariant | `fixed here` | `parse_review_output_v1` now matches `_strict_json.py` duplicate-key (`_reject_dup_keys`) and depth-limit (`RecursionError`, `OverflowError`, `MemoryError`) fail-closed handling. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `MAX_REVIEW_OUTPUT_BYTES` (128 KiB) + `RecursionError` guard prevent pathological nested JSON from crashing worker threads or holding leases unbounded. |
| 6. Authority, identity and scope | `fixed here` | Rejects duplicate JSON keys (Minor `#1`) so a host response cannot hide an invalid branch before a trailing overwrite (`"outcome":"candidate","outcome":"no_candidate"`). |
| 7. Fail closed at limits and on the unknown | `fixed here` | Catches `(ValueError, TypeError, RecursionError, OverflowError, MemoryError)` and rejects `NaN`/`Infinity`, extra keys, and `adopt=true` via `BrainError(INVALID_INPUT)`. |
| 8. What actually left, and to whom | `not applicable` | Reason: inbound response parser; writes zero outbound prompts and prints no raw output in error messages. |
| 9. The world outside the daemon | `holds` | Protects daemon review worker against untrusted/malformed stdout/file JSON written by an external host CLI process. |
| 10. Evidence and oracles | `fixed here` | RED (`RecursionError: Stack overflow` at 90 KiB nested JSON + duplicate-key silent accept) -> GREEN via `test_sp4_2_stage2_json_depth_and_duplicate_keys_fail_closed` (including full worker `parse_error` settlement); mutant `M19` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `parse_review_output_v1` `parse_error` accounting contract across §1, §3, §5, and §8. |

---

## 8. Stage-2 R2 `#383` 3-Part Fix Notes (`2693395`)

### Finding `#1` `[Important]` — Semantic Kind Validation of `OBSERVED_HANDOFF_ITEM` Against Backing Event

1. **Invariant:** Both the projected content and the semantic kind of an `OBSERVED_HANDOFF_ITEM` must be supported by the verified backing capture event (`b_row.summary_kind` / `b_row` canonical kind), never allowing an unrelated payload key on `b_row` to be reinterpreted under a different summary kind from `obs_summary`.
2. **Sibling sweep:** Checked `_sanitized_observed_item_content`, `_infer_summary_kind`, & `load_task_provenance` (`src/superbrain/storage/_skill_review_provenance.py`), `extract_observed_summary` (`src/superbrain/domain/continuity/worker_rules.py`, updated `_infer_summary_kind` parity for `file_edit`/`file_write`/`file_path`), `_evaluate_candidate` (`src/superbrain/domain/improvement/review_input.py`), and `FILTERED_TURN` projection (`load_task_provenance` uses `b_row.summary_kind` directly).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only SQLite/CAS provenance projection; writes zero persistent state. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore CAS `obs_summary` blobs undergo the same `b_row.summary_kind` semantic kind guard on hydration. |
| 3. Old binaries, old data, version fences | `fixed here` | Legacy/mismatched `(raw_kind, b_eid)` items whose `b_row.summary_kind` disagrees with `raw_kind` return `None` and are skipped fail-closed. |
| 4. Every path to the same invariant | `fixed here` | Enforces kind-group match across all 4 `OBSERVED_HANDOFF_ITEM` categories (`user_message`/`user_correction`, `command_exit`/`test_run`, `error`/`error_signature`, `file_changed`) and aligns `_infer_summary_kind` with `worker_rules.py`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Runs inside the single read-only SQLite snapshot in `load_task_provenance`. |
| 6. Authority, identity and scope | `holds` | Preserves `b_row`'s `owner_id`, `repo_id`, `checkout_id`, `source_segment`, and `declared_exposure`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Kind mismatch or missing/unmatched `b_row.summary_kind` returns `None` instead of emitting a spoofed item. |
| 8. What actually left, and to whom | `fixed here` | Blocks projecting an unrelated `text` field inside an exposed `command_exit` event as a `user_message` / `user_correction` candidate in the outbound prompt. |
| 9. The world outside the daemon | `not applicable` | Reason: operates strictly on local SQLite capture/handoff rows and CAS blobs with no external process or network I/O. |
| 10. Evidence and oracles | `fixed here` | RED (`assert 5 == 4`) -> GREEN via `test_sp4_2_stage2_observed_handoff_bound_fail_closed`; mutant `M20` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Aligns `_sanitized_observed_item_content` behavior with §7 Finding `#1` and §9. |

### Finding `#2` `[Important]` — Preserve Live `approval_id` Bindings (`approved=0`) Across `policy.db` Restore

1. **Invariant:** Once issued, an `approval_id` remains permanently bound to its `(owner_id, repo_id, target_profile)` and non-extendable `expires_at` ceiling, and cannot be unbound or retargeted by restoring an older `policy.db` backup.
2. **Sibling sweep:** Checked `carry_forward_recipient_approvals` & `upsert_skill_review_recipient_approval` (`src/superbrain/storage/_policy_skill_review_schema.py`), `set_skill_review_recipient_approval`, `revoke_skill_review_recipient_approval`, & `find_skill_review_recipient_approval` (`src/superbrain/storage/_policy_skill_review.py`), `SkillReviewPolicyRestoreStageHook` (`src/superbrain/storage/_policy_skill_review_restore.py`), and `_has_approved_new_recipient` (`src/superbrain/application/_skill_review_preflight.py`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Restore carry-forward runs atomically on `staged_policy_db` prior to swap; live upserts run inside `_immediate()`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | When `staged is None`, `carry_forward_recipient_approvals` now carries forward active post-backup rows with `approved = 0` (`revoked = live_rev`, `expires_at = live_exp`), keeping bindings locked across single and chained (`B0 -> B1`) restores. |
| 3. Old binaries, old data, version fences | `holds` | `_ensure_recipient_approvals_table` upgrades older backups transparently so carried-forward `approved=0` binding tombstones always persist. |
| 4. Every path to the same invariant | `fixed here` | Both `staged is None` and `staged is not None` branches in `carry_forward_recipient_approvals` preserve `(owner_id, repo_id, target_profile)` and monotonic restrictions. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Serialized under maintenance restore lease and SQLite `_immediate()` lock. |
| 6. Authority, identity and scope | `fixed here` | `find_skill_review_recipient_approval` returns `None` (`approved=0`), while `upsert_skill_review_recipient_approval` raises `REVISION_CONFLICT` on any post-restore retarget, re-approve, or expiry extension. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Post-backup active grants never regain authorization (`approved=0`) on rollback and never unlock `approval_id` reuse. |
| 8. What actually left, and to whom | `holds` | Prevents restoring an older backup from freeing a previously issued `approval_id` to approve a different egress recipient. |
| 9. The world outside the daemon | `not applicable` | Reason: local SQLite policy database persistence and restore hook only; zero external network or process calls. |
| 10. Evidence and oracles | `fixed here` | RED (`DID NOT RAISE BrainError`) -> GREEN via `test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal` (single + chained `B0 -> B1` restore); mutant `M21` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Consistent with §6 Finding `#2` and §7 Finding `#3`. |

### Finding `#3` `[Important]` (+ Test Minors) — Isolate `query_prepare_task_seam` `pending_row` Fallback from Unreadable `cand.exposed_events`

1. **Invariant:** The presence of an ACL-denied or cross-session event in `cand.exposed_events` must not alter `prepare_task` fallback discovery (`readable_pending_refs` or signal gating) for otherwise identical readable inputs.
2. **Sibling sweep:** Checked `query_prepare_task_seam` & `run_automatic_review_scan` (`src/superbrain/application/_skill_review_mcp.py`), `query_checkout_pending_seam_candidates` (`src/superbrain/storage/_skill_review_seam.py`), `preflight_review` (`src/superbrain/application/_skill_review_preflight.py`, uses filtered `exposed` throughout), and Test Minors in `tests/integration/test_sp4_review_input.py` (`4969` aligned `FakeClock` + `dom._skill_review._host_receipt` assertion; `4527` added terminal quota `used_today == 1` & idempotent retry assertions).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only `prepare_task` discovery scan; performs no durable writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore `skill_review_pending` rows remain discoverable when exposed events fail caller read ACL. |
| 3. Old binaries, old data, version fences | `holds` | Preserves `skill_review_pending` `material_refs` fallback semantics identically across W1 and W2 states. |
| 4. Every path to the same invariant | `fixed here` | Replaced `cand.exposed_events` with `readable_exposed` in both `readable_pending_refs` gating and signal evaluation in `query_prepare_task_seam`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Zero extra DB round-trips; keeps `prepare_task` well inside the `<= 1.5s` latency budget. |
| 6. Authority, identity and scope | `fixed here` | Unreadable exposed events neither trigger false fallback signals nor suppress legitimate readable `skill_review_pending` refs. |
| 7. Fail closed at limits and on the unknown | `fixed here` | If both `readable_exposed` and `readable_pending_refs` are empty, candidate is still skipped fail-closed. |
| 8. What actually left, and to whom | `fixed here` | Only ACL-readable refs (`readable_exposed` or `readable_pending_refs`) surface on `SkillReviewSeam`. |
| 9. The world outside the daemon | `not applicable` | Reason: internal kernel `prepare_task` seam projection over local SQLite databases only. |
| 10. Evidence and oracles | `fixed here` | RED (`assert (None is not None)`) -> GREEN via `test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2`; mutant `M22` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Matches `prepare_task` ACL isolation guarantees in §6 Finding `#1` and §7 Finding `#4`. |

---

## 9. Stage-2 R3 `#392` 3-Part Fix Note (`cdb3b6c`)

### Finding `#1` `[Important]` (+ Test Minor) — `OBSERVED_HANDOFF_ITEM` `user_correction` Promotion Guard

1. **Invariant:** Both the content and semantic kind of an `OBSERVED_HANDOFF_ITEM` (including whether a user prompt qualifies as a `user_correction`) must come strictly from its verified backing capture event (`b_row.summary_kind`), never promoted from an ordinary `user`/`user_message` event by an unverified `obs_summary` label.
2. **Sibling sweep:** Checked `_sanitized_observed_item_content`, `load_task_provenance` (`FILTERED_TURN` uses `ev_summary_kind` directly without reading `obs_summary`), and `_infer_summary_kind` (`src/superbrain/storage/_skill_review_provenance.py`), `extract_observed_summary` (`src/superbrain/domain/continuity/worker_rules.py`, writes `("user_message", ...)` tuples for both ordinary user messages and `user_correction`s), and Test Minor in `tests/integration/test_sp4_review_commit_restore.py` (added isolated `target_c` without any pre-backup grant to assert `find_skill_review_recipient_approval(..., target_profile=target_c) is None` after restoring `bkp`).
3. **Lens table:**

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Reason: read-only provenance projection from capture/handoff rows and CAS blobs; writes no durable state. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-restore CAS `obs_summary` blobs evaluate `b_row.summary_kind` with the exact same non-promotion guard. |
| 3. Old binaries, old data, version fences | `fixed here` | Legacy `obs_summary["items"]` entries labeled `"user_correction"` against `"user"`/`"user_message"` backing rows return `None` fail-closed. |
| 4. Every path to the same invariant | `fixed here` | Aligns `OBSERVED_HANDOFF_ITEM` classification (`out_kind = "user_correction" if b_kind == "user_correction" else "user"`) with `FILTERED_TURN` over `b_row.summary_kind`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Single read-only SQLite snapshot without additional I/O or lock acquisition. |
| 6. Authority, identity and scope | `holds` | `b_row` retains exact `owner_id`, `repo_id`, `checkout_id`, `source_segment`, and `declared_exposure`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Refuses `norm == "user_correction"` whenever `b_kind != "user_correction"`, returning `None` instead of emitting a falsely elevated candidate. |
| 8. What actually left, and to whom | `fixed here` | Prevents ordinary `user` events from gaining `"item_kind": "user_correction"` qualifying status in outbound review prompts. |
| 9. The world outside the daemon | `not applicable` | Reason: operates strictly on local SQLite capture/handoff records and CAS blobs with no external process or network I/O. |
| 10. Evidence and oracles | `fixed here` | RED (`assert 5 == 4`) -> GREEN via `test_sp4_2_stage2_observed_handoff_bound_fail_closed`; mutant `M23` killed (`rc=1`). |
| 11. The document agrees with itself | `holds` | Consistent with §7 Finding `#1`, §8 Finding `#1`, and §10. |

---

## 10. Complete Phase 2 Track A 11-Lens Audit Table

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `execute_review_job_op` sequences `prepare_review_job` -> `recheck_before_send` -> `reserve_provider_invocation_and_quota` -> runner spawn -> `parse_review_output_v1` -> `PrivacyFilter` -> atomic `tx_commit_review_candidate` + `finish_review_window_and_settle`; terminal commit crash replays verify fences & return exact `result_ref` + `evidence_ids`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Two-store restore (`SkillReviewRestoreStageHook` + `SkillReviewPolicyRestoreStageHook`) preserves `skill_review_result_lost`, `history_unknown`, `skill_review_accounting_locks`, and revoked/disapproved `skill_review_recipient_approvals` tombstones across normal, chained, and missing/corrupt-live restores. |
| 3. Old binaries, old data, version fences | `fixed here` | Pins `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, `REVIEW_OUTPUT_VERSION`, `accepted_build_digests` + `build_digest` (`cdb3b6c`), `DEFAULT_RECEIPT_MAX_AGE_S`, and `_ensure_recipient_approvals_table` for older v11 backups lacking recipient-approval rows. |
| 4. Every path to the same invariant | `fixed here` | Unified `prepare_window_terminal_settlement_and_check_fences` across `tx_finish_review_window` & `tx_commit_review_candidate`, `verify_review_host_receipt` in `default_review_profile_resolver` + `GuardedReviewRunner`, `readable_exposed`-only gating in `query_prepare_task_seam` + `preflight_review`, `_sanitized_observed_item_content` matching `b_row` digest + `b_row.summary_kind` (refusing `user -> user_correction` promotion), and moved all `adapters/harness/` OS checks to `adapters/os/_o9_*.py`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Mid-job commit conflict checks discard `W1` while permitting `W2`, `query_checkout_pending_seam_candidates` scopes `LIMIT 32` by `holder_principal`, `prepare_task` avoids host CLI spawns (`<= 1.5s`), `parse_review_output_v1` bounds recursion/bytes, and Win32 Job Objects terminate runaway trees at `deadline_s`. |
| 6. Authority, identity and scope | `fixed here` | Commits create only `Evidence`, `Episode`, and `project`-scoped `SkillRevision` (`adopt=False`); `has_source_read_acl` checks `(repo_id, checkout_id, principal_id)`; `query_prepare_task_seam` gates `readable_exposed` before signals & `readable_pending_refs`; `approval_id`s preserve `(owner_id, repo_id, target_profile)` even with `approved=0` across restores. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Pre-send drift, missing/fixture/untrusted-build/expired host receipt (`None`), unconfigured/locked quota, missing/corrupt/conflicting `live_policy_db` recipient approvals, mismatched `OBSERVED_HANDOFF_ITEM` semantic kinds or `user -> user_correction` promotion, ambiguous multi-session `holder_session_ref IS NULL`, empty readable seam material (`manual_submission=False`), oversized prompt/output, `RecursionError`, and duplicate/non-finite JSON all fail closed. |
| 8. What actually left, and to whom | `fixed here` | Prompt sends only canonical `sent_to_recipient` + `completed_model_call_id` items + backing-bound/kind-verified `OBSERVED_HANDOFF_ITEM`s with internal token suppression; `blocked_by_policy` omits `material_refs`; unreadable/cross-principal tasks never surface in `prepare_task`. |
| 9. The world outside the daemon | `fixed here` | Live `claude-openrouter` (`7/7 verified`), `fixture` (`7/7 verified`), and `codex-cli` (`3/7 unsupported`) O9 probes re-executed against `cdb3b6c`; host version probes gated behind O9 receipt verification and skipped on `prepare_task`; combined `python -I` `.pyc` generation validated. |
| 10. Evidence and oracles | `fixed here` | Dual-Python 12-file suites (`793 passed, 1 skipped` on both Py `3.14.3` and Py `3.11.9` at `cdb3b6c`), observed Stage-1/Stage-2/R2/R3 REDs, and `23/23` isolated behavioral mutants killed (`M1`–`M23`). |
| 11. The document agrees with itself | `holds` | All LOCs, SHA-256 digests, commit hashes (`a05642be`, `5557dbc`, `e2e8de7`, `5370d89`, `7038926`, `2693395`, `cdb3b6c`), receipt IDs/digests, `build_digest`, and test counts were measured on `cdb3b6c` and match [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md) and [sp4-0-receipts/](sp4-0-receipts/). |
