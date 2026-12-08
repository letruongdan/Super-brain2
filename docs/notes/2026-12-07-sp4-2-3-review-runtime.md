# SP4-2 & SP4-3 Runtime, Provenance, Commit/Restore & `I2-OS-01` Verification

**Date:** 2026-12-08 · **Branch:** `swarm-sp4-review-runtime-e6dd0f44` · **Baseline (`B1`):** `a05642be2841c967ec996103fa575c1e0a352660` · **Code commits (`src/`/`tests/`):** `5557dbc` (`I2-OS-01` + SP4-2/SP4-3 runtime & tests), `e2e8de7` (`test(sp4-2): strengthen pre-send policy drift zero-invocation assertion`), `5370d89` (`fix(sp4): close Stage-1 ACL/seam, recipient restore revocation, and terminal retry fences`)

---

## 1. Summary of Deliverables

1. **`I2-OS-01` OS-Boundary Extraction (`59 OsBoundaryViolation` -> `0`):**
   - Moved OS-specific checks and Win32/POSIX primitives (`ctypes`, `msvcrt`, `sys.platform`, `os.name`, `tempfile.gettempdir*`, `platform`, etc.) out of `src/superbrain/adapters/harness/{_bounded_pipe.py,_env_isolation.py,_process_identity.py,_process_tree.py,_profile_binding.py,_scratch_win32.py,_win32_job.py,review_profile.py}` into `src/superbrain/adapters/os/{_o9_platform.py,_o9_process_identity.py,_o9_scratch_win32.py,_o9_win32_job.py}` while keeping all `src/**/*.py <= 600` LOC and `lint-imports` layer contracts intact.
   - Refreshed all three live O9 host probe receipts in [sp4-0-receipts/](sp4-0-receipts/) on `CODE_SHA=5370d89` (`build_digest = sha256:66bd06e6374f320b16338ef402c921967597c8858b7d7e51a707a412eceedea4`): `claude-openrouter` (`rcpt-sp4-o9-claude-openrouter-1d9ce366`, **`7/7 verified`**), `fixture` (`rcpt-sp4-o9-fixture-565302e5`, **`7/7 verified`**), and `codex-cli` (`rcpt-sp4-o9-codex-cli-9717af36`, **`3/7 unsupported`**, `tool_restriction=shell_tool_executed`), recorded in [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md).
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

## 2. Owned Surface Inventory (`a05642be..5370d89`, All `src/` `<= 600` LOC)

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
| [src/superbrain/application/_skill_review_mcp.py](../../src/superbrain/application/_skill_review_mcp.py) | 428 | `sha256:7924ae07d1879da91a8dd0ba9a8dc102e8a2a1882d35e382dbf2d40dd98b01cc` |
| [src/superbrain/application/_skill_review_preflight.py](../../src/superbrain/application/_skill_review_preflight.py) | 470 | `sha256:efc603dec05de1c6c7e9e530a2ff582742fd9bb346786bdeb3d8d8437c723f6a` |
| [src/superbrain/application/skill_review.py](../../src/superbrain/application/skill_review.py) | 597 | `sha256:3f6dd99ec411fb759e9d799ceb98fd036eb35c498d4d10339e70ef862ff30b8e` |
| [src/superbrain/composition/_daemon_handoff_factory.py](../../src/superbrain/composition/_daemon_handoff_factory.py) | 307 | `sha256:dabbbc42d99097839f3f6a69c7924c01b2c4739188a1c3e48552ae6f275aece3` |
| [src/superbrain/composition/daemon_entry.py](../../src/superbrain/composition/daemon_entry.py) | 576 | `sha256:725fa3936eb02b509da0046e19580fb8f4232bb7a4359bb1e295e1d6a37e692f` |
| [src/superbrain/domain/improvement/__init__.py](../../src/superbrain/domain/improvement/__init__.py) | 75 | `sha256:b4d105fbff67c2575deec53402c1859f89336a148b6230b56c6c15f4e525e0f7` |
| [src/superbrain/domain/improvement/_review_models.py](../../src/superbrain/domain/improvement/_review_models.py) | 497 | `sha256:d7fa7c2c619883e0fe9beb1e2df1adb3f650f695b85d65b0db8cca642557ea8a` |
| [src/superbrain/domain/improvement/admission.py](../../src/superbrain/domain/improvement/admission.py) | 102 | `sha256:b2f656fb89a072e0db8d8ab330aa840d4703f959d4523a7656b7008e6bc954ee` |
| [src/superbrain/domain/improvement/review_input.py](../../src/superbrain/domain/improvement/review_input.py) | 595 | `sha256:c2956f83b110467d1873dd09b4126bc13abfacf81d9c1d821c00a1eaf7756953` |
| [src/superbrain/domain/improvement/review_output.py](../../src/superbrain/domain/improvement/review_output.py) | 191 | `sha256:c108bad2379878448c9c7fce294e04aaba5d2c932f9432573a5874b27e69faf3` |
| [src/superbrain/ports/_skill_review_store.py](../../src/superbrain/ports/_skill_review_store.py) | 534 | `sha256:a57cf235b0d2ecb5481a0d32dbeee2c212347b62f699a1af368ae5bf9be3c48f` |
| [src/superbrain/storage/_policy_skill_review.py](../../src/superbrain/storage/_policy_skill_review.py) | 593 | `sha256:5cdadffba98b9fca744afadb3fff1ee4420097ae8bfb679cd5a79d1159c365af` |
| [src/superbrain/storage/_policy_skill_review_restore.py](../../src/superbrain/storage/_policy_skill_review_restore.py) | 594 | `sha256:230a9b875d6da6e1ecdbd4d41c24d47692c64fd128eb4a09bb8d11af1efb5efe` |
| [src/superbrain/storage/_policy_skill_review_schema.py](../../src/superbrain/storage/_policy_skill_review_schema.py) | 298 | `sha256:67dcaba9993c3a88a27a2eba5fd5bd1584e26bb69ae3d1c4b1255bc3014230e8` |
| [src/superbrain/storage/_skill_review_commit.py](../../src/superbrain/storage/_skill_review_commit.py) | 260 | `sha256:e6dab95646ff32706198ab27f342e812628af332b3e6e6f0f85c10150bcbf360` |
| [src/superbrain/storage/_skill_review_provenance.py](../../src/superbrain/storage/_skill_review_provenance.py) | 532 | `sha256:35725e5e09c21817f769cca4e5d25c41e14a4c2c8a5e03a4d26b9ba44ffb66c3` |
| [src/superbrain/storage/_skill_review_seam.py](../../src/superbrain/storage/_skill_review_seam.py) | 184 | `sha256:d2bec849a3e243853e1daf630ed93d2620809e2893d9a0d55a5946ed8a0a1e1b` |
| [src/superbrain/storage/_skill_review_store.py](../../src/superbrain/storage/_skill_review_store.py) | 575 | `sha256:bab10d40ee0d5c61069a8381f2749c6879dcb76ae70cd185ec26dcc7a7a8521a` |
| [src/superbrain/storage/_skill_review_tx.py](../../src/superbrain/storage/_skill_review_tx.py) | 534 | `sha256:c8d4048412b32d5d029bf879ad6627635675e79847c6a0dfd64bdb231c95b4a4` |
| [src/superbrain/storage/skill_review.py](../../src/superbrain/storage/skill_review.py) | 341 | `sha256:2845ad72138e245fec36b4c1104b20b90efbe340286d7de32b9974f4ca1b8fc9` |
| [tests/integration/test_sp4_review_commit_restore.py](../../tests/integration/test_sp4_review_commit_restore.py) | 2161 | `sha256:93b2102185e3f730a51f7437388d1799fc15866df5901eeb8ed6aa3de8f049d3` |
| [tests/integration/test_sp4_review_host_profile.py](../../tests/integration/test_sp4_review_host_profile.py) | 14381 | `sha256:e042f2eb54c7934f60145df3288e4a0ee813c8f96d5b003f1b93ac262ec32ad2` |
| [tests/integration/test_sp4_review_input.py](../../tests/integration/test_sp4_review_input.py) | 4524 | `sha256:b04f02e5b7a0814db3b6a7ac5fab77b8bf45c23eb88a0ac251af1cca2f130790` |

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

---

## 4. Isolated Single-Fault Behavioral Mutations (`14/14 KILLED` on `5370d89`)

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

---

## 5. Dual-Python & Static Gate Verification Matrix (`5370d89`)

| Check | Command Scope | Result |
|---|---|---|
| `src/**/*.py <= 600` LOC | All Python files under `src/` | Exit `0` (`OVER_600: []`) |
| Ruff lint | `uv run ruff check src tests scripts` | Exit `0` (`All checks passed!`) |
| Import-linter | `uv run lint-imports` | Exit `0` (`Analyzed 346 files, 2414 dependencies. Contracts: 2 kept, 0 broken.`) |
| Mypy strict | `uv run mypy src tests scripts` | Exit `0` (`Success: no issues found in 649 source files`) |
| Architecture & `I2-OS-01` | `uv run pytest -q tests/architecture/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/architecture/test_t9_ci_seal.py` | Exit `0` (`17 passed in 12.11s`) |
| Combined `.pyc` regression | `uv run pytest -q tests/storage/test_sp3_skill_restore.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`141 passed, 1 skipped in 213.07s`) |
| SP4-3 commit/restore/latency suite | `uv run pytest -q tests/integration/test_sp4_review_commit_restore.py` | Exit `0` (`8 passed in 13.56s`) |
| Full Py `3.14.3` suite (16 test files) | `test_imports`, `test_remediation_i2_os01` (arch & storage), `test_t9_ci_seal`, `test_restore*`, `test_remediation_c02_*`, `test_sp3_skill_restore`, `test_restore_and_migration_i3`, `test_i3_4_restore_regressions`, `test_sp4_review_host_profile`, `test_sp4_review_input`, `test_sp4_review_commit_restore`, `test_sp4_review_admission`, `test_sp4_skill_promotion` | Exit `0` (`834 passed, 1 skipped in 340.62s`; skip is OS symlink unavailable on non-CI Windows) |
| Full Py `3.11.9` parity (same 16 files) | `venv311` (`3.11.9`), cleared `cpython-311` `.pyc`, fresh `PYTHONPYCACHEPREFIX`, `PYTHONPATH=<ws>\src;<ws>` | **`832 passed, 1 skipped, 2 errors in 406.22s`** (`1` OS symlink skip; `2` `ERROR at setup` in `inc2_installed_env` at `tests/support/inc2_fixture.py:156` in `tests/integration/test_restore_and_migration_i3.py` because shared external `venv311` lacks `hatchling` for `uv build --wheel --no-build-isolation --offline`) |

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

## 7. Complete Phase 2 Track A 11-Lens Audit Table

| Lens | Status | Reason / Verification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `execute_review_job_op` sequences `prepare_review_job` -> `recheck_before_send` -> `reserve_provider_invocation_and_quota` -> runner spawn -> `parse_review_output_v1` -> `PrivacyFilter` -> atomic `tx_commit_review_candidate` + `finish_review_window_and_settle`; terminal commit crash replays verify fences & return exact `result_ref` + `evidence_ids`. |
| 2. Restore, rollback and migration rewind state | `fixed here` | Two-store restore (`SkillReviewRestoreStageHook` + `SkillReviewPolicyRestoreStageHook`) preserves `skill_review_result_lost`, `history_unknown`, `skill_review_accounting_locks`, and revoked/disapproved `skill_review_recipient_approvals` tombstones across normal, chained, and missing/corrupt-live restores. |
| 3. Old binaries, old data, version fences | `fixed here` | Pins `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, `REVIEW_OUTPUT_VERSION`, `build_digest` (`5370d89`), and `_ensure_recipient_approvals_table` for older v11 backups lacking recipient-approval rows. |
| 4. Every path to the same invariant | `fixed here` | Unified `prepare_window_terminal_settlement_and_check_fences` across `tx_finish_review_window` & `tx_commit_review_candidate`, unified ambiguous multi-session guards across `resolve_task_session_binding` / `list_pending_auto_review_tasks` / `query_checkout_pending_seam_candidates`, and moved all `adapters/harness/` OS checks to `adapters/os/_o9_*.py`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Mid-job commit conflict checks discard `W1` while permitting `W2`, `query_checkout_pending_seam_candidates` scopes `LIMIT 32` by `holder_principal`, `prepare_task` meets `<= 1.5s`, and Win32 Job Objects terminate runaway trees at `deadline_s`. |
| 6. Authority, identity and scope | `fixed here` | Commits create only `Evidence`, `Episode`, and `project`-scoped `SkillRevision` (`adopt=False`); `has_source_read_acl` checks `(repo_id, checkout_id, principal_id)`; `query_prepare_task_seam` isolates caller principal & checkout markers; revoked recipient `approval_id`s cannot be un-revoked. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Pre-send drift, missing/fixture host receipt (`None`), unconfigured/locked quota, missing/corrupt `live_policy_db` recipient approvals, ambiguous multi-session `holder_session_ref IS NULL`, empty readable seam material (`manual_submission=False`), oversized prompt/output, and invalid JSON constants all fail closed. |
| 8. What actually left, and to whom | `fixed here` | Prompt sends only canonical `sent_to_recipient` + `completed_model_call_id` items with internal token suppression; `blocked_by_policy` omits `material_refs`; unreadable/cross-principal tasks never surface in `prepare_task`. |
| 9. The world outside the daemon | `fixed here` | Live `claude-openrouter` (`7/7 verified`), `fixture` (`7/7 verified`), and `codex-cli` (`3/7 unsupported`) O9 probes re-executed against `5370d89`; combined `python -I` `.pyc` generation validated (`141 passed, 1 skipped`). |
| 10. Evidence and oracles | `fixed here` | Dual-Python 16-file suites (`834 passed, 1 skipped` Py `3.14.3`; `832 passed, 1 skipped, 2 errors` Py `3.11.9` with external `venv311` `hatchling` setup scope), observed REDs, and `14/14` isolated behavioral mutants killed (`M1`–`M14`). |
| 11. The document agrees with itself | `holds` | All LOCs, SHA-256 digests, commit hashes (`a05642be`, `5557dbc`, `e2e8de7`, `5370d89`), receipt IDs/digests, `build_digest`, and test counts were measured on final `5370d89` and match [2026-12-06-sp4-0-o9-cleanup-hardening.md](2026-12-06-sp4-0-o9-cleanup-hardening.md) and [sp4-0-receipts/](sp4-0-receipts/). |
