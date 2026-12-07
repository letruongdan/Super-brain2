# Graph Report - swarm-sp4-core-builder-593e7ef8  (2026-12-07)

## Corpus Check
- 763 files · ~1,602,867 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .lock 1)

## Summary
- 21252 nodes · 89776 edges · 456 communities (350 shown, 106 thin omitted)
- Extraction: 76% EXTRACTED · 24% INFERRED · 0% AMBIGUOUS · INFERRED: 21599 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `6a562709`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- _outbox_io.py
- mcp_call_frame
- GuardedReviewRunner
- CaptureEventRecord
- errno
- reopen_kernel_job_runtime
- test_capture_legacy_gap_replay.py
- test_kernel_daemon.py
- _fault_tx_record_gate
- test_i4_r7_remediation.py
- ApplyJournal
- tighten_data_root_permissions
- ReviewRunnerPort
- SkillReviewStorePort
- test_i4_r4_remediation.py
- OsAdapters
- KindRegistry
- Path
- _log_rotate.py
- SkillService
- _scratch_pin.py
- 1. Summary & Changes Implemented
- _server_http.py
- ResourceDigest
- approvals.py
- os_adapters
- _post_operator
- prepare_init_recovery
- CallResult
- sp4_promotion_fixtures.py
- CallContext
- create_store_backup
- SkillStore
- TransportTemplate
- inc2_native.py
- KernelRecord
- Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)
- Path
- OutboxPermissionsPort
- .on_stage_store
- test_doctor_fix.py
- test_signer_and_layer2_authority.py
- JobRecord
- run_gate
- test_i4_vanished_entry_walk.py
- KernelBridge
- KernelTx
- test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent
- test_kernel_native_receipt_contract.py
- test_sp3_skill_restore.py
- open_runtime
- _privacy_rules.py
- DaemonDoctorRunner
- test_paths.py
- test_capture_envelope_and_privacy.py
- test_gate_receipt.py
- test_t8_review_p01_r3_spellings.py
- OutboxSpool
- test_i4_r3_remediation.py
- review_profile.py
- test_t9_gate_job_drain.py
- PrivacyFilter
- test_ledger.py
- test_t9_r02_socket_observation_lifetime_and_post_close_lookup_rejection
- crash_cases.py
- OwnerLoop
- _observe_raw_file_io
- test_cas.py
- FakeClock
- merger.py
- SkillRevisionView
- db_of
- test_kernel_receipts.py
- canonical_json
- test_durable.py
- stat
- kernel_job_service
- reopen_kernel_job_runtime
- test_i4_r7_leased_payload_settlement.py
- execute_prepared_review
- SignerRecord
- LineageRef
- DeferredCallbackFuture
- permissions.py
- test_remediation_i2_t3_lineage.py
- test_t9_client_sighting.py
- test_cas_gc.py
- schema.py
- test_i2_close_01_wire_replay.py
- test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises
- BoundedJsonWorker
- Runtime
- _wire_handoff.py
- test_loopback_frames.py
- _kernel_jobs.py
- test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses
- JsonValue
- _win_atomic_append_no_follow
- restore_store
- SkillRef
- Inc2ChildProcess
- test_remediation_c01_r4_reading_leftovers.py
- Path
- test_kernel_privacy.py
- test_t8_closure_privacy.py
- ArtifactSendAttempt
- reopen_kernel_job_runtime
- 1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`)
- test_gate_time_budget.py
- 2026-11-26-sp2-4-review-cbd9bf7-fix-note.md
- Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan
- LoopbackServer
- test_remediation_c08_gate_environment.py
- test_t9_libproc_client_pid.py
- PolicyAccountingMixin
- _ArbiterTestSession
- test_remediation_c08_r6_root_itself.py
- OwnerSession
- _drive
- _evaluate_candidate
- FixturePromotionStore
- test_i4_r6_job_payload_holder.py
- CaptureFixture
- test_win32_job_object_lifecycle_and_non_win32_graceful_noop
- UsageRecord
- ContentStore
- test_outbox_durability_and_limits.py
- PermissionGuard
- test_i4_a1_a2_job_lifecycle.py
- utc_timestamp
- Path
- test_operator_doctor_report_state_change_between_phase1_and_phase3
- storage/test_remediation_i2_os01.py
- TransportHarness
- ApprovalMessage
- verify_backup
- worker_rules.py
- test_t8_closure_privacy_r2_gates.py
- Runbook · `brain doctor`
- Path
- _install_loopback_server_hooks
- test_t8_review_w01_private_equivalence.py
- .test_shutdown_drains_with_one_grace_and_closes_transport
- test_remediation_i2_t4a.py
- _skill_ops.py
- test_t8_closure_privacy_r2_gates.py
- submit_episode
- test_t9_checkout_spelling.py
- _safe_hooks
- _policy_skills.py
- InstalledMcpPipeSession
- SkillReviewService
- review_input.py
- test_remediation_c08_r2_real_probe.py
- test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper
- AsyncThunkNotifier
- test_t8_review_r01_path_enforcement.py
- test_i4_r8_doctor_integrity_settle.py
- test_i4_r8_blob_verify_transient.py
- local.py
- test_i3_1_review_regressions.py
- AuthGate
- Path
- test_i2_close_01_canonical_compat.py
- _posix_dev_ino_sim
- WorkspaceBinding
- Txn
- test_bounded_worker.py
- process_started_at_for_pid
- bootstrap_templates.py
- AssuranceLevel
- collect
- test_outbox_r8_migration_and_limits.py
- stdio.py
- _ScandirStatEntryProxy
- LockHandle
- Kế hoạch trích xuất Super-brain2
- test_r6_doctor_snapshot_is_not_starved_by_periodic_maintenance
- .value
- IdGenerator
- ToolCommand
- IntentKind
- .at
- test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks
- Path
- test_imports.py
- test_cli_init_and_authority.py
- _ControllableOffsetClock
- test_remediation_c04_r2_cas_siblings.py
- test_tls_expiring_health_zero_request_io_while_periodic_doctor_due
- init_entry.py
- _NonOwnerParentPermissions
- ProducerCaptureGap
- PolicySessionMixin
- toml_tables.py
- test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths
- 5. Phân loại lỗi, redaction và quy tắc stop/cleanup
- .test_untrusted_http_admission_never_reaches_owner
- MonkeyPatch
- _hook_adapter_bridge.py
- json_hook_groups.py
- test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations
- ci_steps
- ToolCommand
- prepare_review_job
- FailingParentSync
- SkillGetResultView
- WindowsPublisher
- .on_stage_policy
- inc3_i34_crash_child.py
- test_pre_job_fault_kills_and_reaps_suspended_process
- test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches
- test_native_hook_config_schema.py
- _handler
- digest_bytes
- 2026-10-30-super-brain2-system-design.md
- Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)
- core/errors.py
- inc2_t8_child.py
- assert_promotion_state_unchanged
- The lenses
- The lenses
- The lenses
- ExposureEvidence
- test_stage2_round6_event_refs_digest_tokens_strenum_and_clone
- with
- Endpoint
- NativeHostReceipt
- test_codex_remediation_c3_i5_i11
- _loopback_wire.py
- _drive
- _make_unpinned_os
- Trace
- test_remediation_c01_r4_reading_leftovers.py
- Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native
- test_physical_fs_and_no_replace.py
- test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning
- _grant_wide_access
- gate-windows-worker
- ast
- test_t8_closure_privacy_r5_shapes.py
- test_i4_r9_doctor_payload_fault_classification.py
- Counter
- test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator
- execute_fix
- StoreKernelTx
- os/workspaces.py
- SP4-0 · Hồ sơ host O9, NativeHostReceipt và Đề xuất Quyết định §19
- SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive
- ports/skills.py
- RealPytestRunner
- map_os_error
- _AdmittedOwnerSession
- run_sp2_doctor_probes
- test_t8_review_p01_n03_edge_cost.py
- os_adapters
- test_t8_closure_privacy_r4_literals.py
- architecture/test_remediation_i2_os01.py
- _run_main
- test_swap.py
- ServedReceiptRecord
- Super-brain2 Parallel Development Implementation Plan
- 2026-11-26-sp3-skill-loop.md
- steps
- adapt_harness_event
- os
- raw_i33_store
- test_a_retry_in_a_new_process_syncs_cas_before_the_ref
- PolicyStore
- gate-macos-aggregate
- sqlite_error
- BrainError
- _tls_identity.py
- test_win32_failed_child_setup_releases_owned_resources
- Phát hiện
- Phát hiện cần xử lý
- kernel_schema.py
- worker
- test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order
- review_web_entry.py
- run_observed_owner
- 3. Verbatim Isolated Mutation Diffs & Receipts
- ShutdownReport
- WindowsPublisher
- portability
- host_version.py
- continuity_refresh_handler
- admit_existing_pair
- main.py
- Stage-2 Round-3 Fix Notes (`@codex-reviewer` `#26`: F1–F9, M1–M3)
- Phát hiện
- test_stop_before_ready_does_not_depend_on_background_event_conversion
- GIT_CONFIG_COUNT
- _init
- Path
- ServedReceiptRecord
- compute_checkout_config_digest
- .path
- test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access
- test_t8_closure_normalize.py
- test_t8_closure_privacy_r3_casefold.py
- inc3_crash_child.py
- windows
- _skill_delivery_store.py
- _plant_squatter_hook
- test_any_exception_from_the_real_probe_is_a_reason
- _patch_doctor_enqueue_busy
- retry-safe-sqlite-migration-check
- _live_internal_tokens
- _BlockingPermissions
- gate-windows-aggregate
- matrix
- with
- _raise_not_found_variant
- _kernel_approval.py
- StoreProposalAdapter
- Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7
- Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3
- Review vòng 5 (đóng) · Plan SP1 đợt 2
- TrackingSocket
- test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification
- gate
- gate-macos-worker
- on
- env
- scope
- on
- child
- test_windows_m1_workflow_fallback_selector_behavior
- test_r5_f7_zero_budget_drain_skips_blocking_stdout_stderr_close
- test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe
- test_gate_serial_phase.py
- evaluate_takeover_edit_gate
- test_faults.py
- _tighten_case
- JobService
- test_finish_honors_cutoff_under_observed_join_leeway
- Kết quả O11a qua OpenRouter
- shim_entry.py
- main
- LedgerEntry
- LeasedAttempts
- AGENTS.md
- CLAUDE.md
- _run_migrate_child
- CaptureHealthSnapshot
- WorkspaceBinding
- super-brain2
- assets.py
- test_t8_closure_privacy_r5_paths.py
- Stage-2 Round-2 Fix Notes (`@codex-reviewer` `#16`: F1–F8, M1–M2)
- Bàn giao SP1 đợt 1: nền tảng storage
- Báo cáo re-review độc lập SP3-0 vòng 5
- KernelIdempotencyStore
- Fix Note · Review độc lập SP3-0 (F1–F6)
- _kernel_schema_v4.py
- SendAttemptTracker
- Báo cáo re-review độc lập SP3-0 vòng 7
- _RetryLane
- SP3-6 Codex Round 21 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts
- SP3-0 · Fix note sau review toàn bộ SP3
- test_snapshot_process_parents_fails_closed_without_no_more_files
- PathSafety
- Stage-2 Round-10 Fix Notes (`@codex-reviewer` `#126`: F1, F1-adj, F2-adj, F4, F5, M1–M2)
- is_seq_acked_in_pages
- ErrorCode
- test_t9_r05_win32_job_pids_cap_break_on_large_assigned_count
- _FailOnSecondWriteBuffer
- Báo cáo re-review độc lập SP3-0 vòng 4
- ._apply_two_stage
- test_r59_posix_confined_enotdir_and_full_path_errors
- check_project_content
- O11c · Cửa sổ công việc Super-brain2
- Báo cáo re-review độc lập SP3-0 vòng 6
- _DeniedTaskOwnerReads
- _run_doctor_fix_offline
- Báo cáo re-review độc lập SP3-0 vòng 8
- test_is_worktree_registered_tolerates_broken_unrelated_worktree_entries
- _inject_close_fail_2
- _digest_field
- win_pinned_security_descriptor
- register_outbox_dir_renamer
- _decode
- test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff
- UnforeseenPreflightError
- wrap
- transport_template
- _AfterFlushClock
- _require_strict_positive_int
- test_s2_r11_bounded_io_close_lock_contention_and_deadline_start
- fake_unsupported_ace
- _ConfigObserved
- SkillDeliveryHeaderView
- ProjectionHandler
- _build_two_thread_k32

## God Nodes (most connected - your core abstractions)
1. `BrainError` - 2347 edges
2. `ErrorCode` - 1514 edges
3. `JsonValue` - 977 edges
4. `os_adapters()` - 823 edges
5. `OsAdapters` - 722 edges
6. `FakeClock` - 676 edges
7. `digest_bytes()` - 591 edges
8. `canonical_json()` - 383 edges
9. `new_id()` - 339 edges
10. `seed_principal_and_credential()` - 328 edges

## Surprising Connections (you probably didn't know these)
- `M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note` --references--> `reconcile_skill_activations_for_runtime()`  [INFERRED]
  docs/reviews/2026-12-04-sp3-6-review-fix-note.md → src/superbrain/composition/_daemon_handoff_factory.py
- `Pinned O9 Host Receipt Verdicts (`win32`, `sp4-o9-local-observer-v1`)` --references--> `GuardedReviewRunner`  [INFERRED]
  docs/notes/2026-12-07-sp4-decisions-locked.md → src/superbrain/adapters/harness/review_profile.py
- `1. Invariant` --references--> `ArtifactReadAck`  [INFERRED]
  docs/reviews/2026-11-26-sp2-4-review-bb223a6-fix-note.md → src/superbrain/core/_kernel_send_attempts.py
- `Mã trạng thái và stage lỗi chuẩn` --references--> `AuthGrantStamp`  [INFERRED]
  docs/design/sp1-increment2-native-checklist.md → src/superbrain/core/_kernel_daemon.py
- `SP1 increment 2 re-review validation` --references--> `CallContext`  [INFERRED]
  docs/reviews/2026-11-05-sp1-increment2-rereview-validation.md → src/superbrain/core/kernel.py

## Import Cycles
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_i34_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc4_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/sp2_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_server.py -> src/superbrain/cli_api/_loopback_server_flow.py -> src/superbrain/cli_api/_loopback_server.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_connect.py -> src/superbrain/cli_api/loopback.py -> src/superbrain/cli_api/_loopback_connect.py`
- 2-file cycle: `src/superbrain/composition/_daemon_serve_config.py -> src/superbrain/composition/daemon_entry.py -> src/superbrain/composition/_daemon_serve_config.py`
- 2-file cycle: `src/superbrain/storage/_handoff_delivery.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_delivery.py`
- 2-file cycle: `src/superbrain/storage/_handoff_reads.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_reads.py`
- 2-file cycle: `src/superbrain/storage/_handoff_apply.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_apply.py`
- 2-file cycle: `src/superbrain/storage/_handoff_mutations.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_mutations.py`
- 2-file cycle: `src/superbrain/storage/_handoff_headers.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_headers.py`
- 2-file cycle: `src/superbrain/composition/_daemon_session.py -> src/superbrain/composition/_daemon_session_work.py -> src/superbrain/composition/_daemon_session.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_ops.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_work.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/application/_owner_loop_queue.py -> src/superbrain/application/owner_loop.py -> src/superbrain/application/_owner_loop_queue.py`
- 2-file cycle: `src/superbrain/application/_approvals_actions.py -> src/superbrain/application/approvals.py -> src/superbrain/application/_approvals_actions.py`
- 2-file cycle: `src/superbrain/storage/_session_handoffs.py -> src/superbrain/storage/sessions.py -> src/superbrain/storage/_session_handoffs.py`
- 2-file cycle: `src/superbrain/storage/_workspace_projections.py -> src/superbrain/storage/workspaces.py -> src/superbrain/storage/_workspace_projections.py`
- 2-file cycle: `src/superbrain/storage/_kernel_schema_v4.py -> src/superbrain/storage/kernel_schema.py -> src/superbrain/storage/_kernel_schema_v4.py`

## Communities (456 total, 106 thin omitted)

### Community 0 - "_outbox_io.py"
Cohesion: 0.03
Nodes (75): 1. Fix Notes Đầy Đủ Theo 11 Thấu Kính (`skills/review-lens/SKILL.md`), 1. Invariant, 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal2-P2a (P2): Vòng Đời Kết Nối Trong Ca Đối Chứng Lookup PID (`test_kernel_native_receipt_contract.py`), Finding SP2-1D20C1C-P2 (P2): Bỏ Qua Kiểm Tra Quyền Thư Mục Đích Xuất Hiện Sau `_scan_outbox` (`outbox.py:428-436`), Finding SP2-V10-01 (P1): Khôi phục oracle near-deadline `100 ms` & kiểm PID thiếu/mất (`test_kernel_native_receipt_contract.py:5683`) (+67 more)

### Community 1 - "mcp_call_frame"
Cohesion: 0.04
Nodes (52): Task 7 · CLI và MCP stdio shim, build_tool_caller(), _call(), ToolCallUncertain, _extract_mcp_tool_envelope(), _http_response(), _LocalTlsMockServer, _make_profile_bundle() (+44 more)

### Community 2 - "GuardedReviewRunner"
Cohesion: 0.02
Nodes (153): 5. Tự kiểm 11 Review Lens cho SP4-0, Việc có thể triển khai độc lập (nhánh fallback và fixture), 2. Review Remediation Fix Notes (Per-Finding 3-Part Notes), 4. Per-Profile O9 Verdicts (`win32`, Observer `sp4-o9-local-observer-v1`), R1 M1 (Observed Identity Count & Native `0.25s` Deadline Probe Scope), R2 F2 (Pre-`Popen` Non-`win32` Refusal & Platform-Scoped Tests), R6 F1 (`--output-format stream-json --verbose` Tool-Block & Envelope Verification for Claude), R6 F2 (Bound Collective Refusal Predicate & Removal of Unbound `"all 4"` / `"read-only"`) (+145 more)

### Community 3 - "CaptureEventRecord"
Cohesion: 0.05
Nodes (60): Stage-2 `#8`–`#10` [Minor] — Bounded Keyset Auto-Scan (`>64` SQL Candidates), Wire Parity Diagnostics & SP4-3 O9 Daemon Note, run_daemon_review_scan(), CaptureEventRecord, _session_store_factory(), SessionStore, _read_a(), _read_b(), _verify_and_reenable() (+52 more)

### Community 4 - "errno"
Cohesion: 0.32
Nodes (4): _enospc(), test_directory_sync_on_a_full_disk_is_storage_full(), test_metadata_writes_on_a_full_disk_are_storage_full(), _full_for()

### Community 5 - "reopen_kernel_job_runtime"
Cohesion: 0.03
Nodes (80): _acl_or_mode(), _base_utc_now(), _init_doctor_root(), _post_tls(), _ro_db(), _running_owner_loop(), _running_serve(), _ssh_sig_b64() (+72 more)

### Community 6 - "test_capture_legacy_gap_replay.py"
Cohesion: 0.33
Nodes (6): fallback_gap_id(), _commit(), _gap(), _stored_gap(), test_other_gap_mismatches_at_a_committed_slot_stay_conflicts(), test_upgrade_replays_a_slot_derived_gap_onto_an_acked_legacy_gap()

### Community 7 - "test_kernel_daemon.py"
Cohesion: 0.03
Nodes (71): Thứ tự thực hiện 6a–6b, create_daemon_owner_loop(), serve(), DaemonTestHooks, RecoveryCounts, _artifact_args(), _assert_tcp_listening(), _clone_owner_only_tree() (+63 more)

### Community 8 - "_fault_tx_record_gate"
Cohesion: 0.07
Nodes (17): _count_claimed_reconciles(), _fault_commit_run_ack_once(), _transact(), _fault_tx_record_gate(), _on_append(), _transact(), _cli(), _commit_other_owner_runs() (+9 more)

### Community 9 - "test_i4_r7_remediation.py"
Cohesion: 0.11
Nodes (25): _make_dir_link(), _patch_scandir_entry_stat(), _on_stat(), _wrapped(), _reparse_file_stat(), _subtree(), test_r7_adapter_problems_survives_vanish_and_recreate(), test_r7_control_existing_not_found_with_denied_lstat_still_fails_closed() (+17 more)

### Community 10 - "ApplyJournal"
Cohesion: 0.04
Nodes (116): ApplyJournal và recovery_grant (SP1 đợt 3, I3-3), _is_applied_rollback_journal(), _project_missing_turns(), _record_failed_journal(), _save_recovery_marker(), _settle_case93_ended_grant(), _verify_applied_on_disk(), _verify_rolled_back_on_disk() (+108 more)

### Community 11 - "tighten_data_root_permissions"
Cohesion: 0.09
Nodes (15): _assert_expected_entry_type(), ensure_no_links_in_tree(), FixInterrupted, _is_link(), _resolve_pre_identity(), _scandir_below_root(), tighten_data_root_permissions(), _verify_and_secure() (+7 more)

### Community 13 - "SkillReviewStorePort"
Cohesion: 0.06
Nodes (24): 3. Stage-2 Codex Review `#316` 3-Part Fix Notes (`#1`–`#10`), Finding `#1` [Critical] — Pre-Commit Quota Reservation, W1 Slot Preservation, MCP Idempotency Safety & Retry `ProviderInvocation` Ordering, Stage-2 `#1` [Critical] — Current-UTC-Bucket, Enabled-Quota & Live-Reservation Validation at Worker Invocation, Stage-2 `#4` [Important] — Active Lease Requirement, Per-Attempt Settlement Isolation & Explicit `review_invocation_id` Verification, Stage-2 `#5` [Important] — Idempotent Post-Terminal Settlement Resume & Restart Reconciliation, Stage-2 `#6` [Important] — Release Quota Reservation on `stage_blob` Failure in Direct Admission, Stage-2 `#7` [Important] — Automatic W1 Signal Gate, Transactional W2 Slot Fence, Active-Reuse Binding Parity, Same-Window Terminal Retry & Commit-Time §8.10:899 Preconditions, finish_review_window_and_settle() (+16 more)

### Community 14 - "test_i4_r4_remediation.py"
Cohesion: 0.05
Nodes (60): _checkout(), _deep_health(), _doctor_jobs(), _doctor_runs(), _drop_store_owner(), _Env, _job_payload(), _patch_doctor_commit_failure() (+52 more)

### Community 15 - "OsAdapters"
Cohesion: 0.04
Nodes (71): R3-01 · P1 · Chặn phục vụ skill sau disaster recovery khi thiếu `policy.db` sống, C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass, Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification, 6.1 Original RED (observed on Round 8 test cases BEFORE Round 8 `src/` / `docs/` edits), 6.2 Final GREEN & Static Checks (after all edits and mutation restorations), 6.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), 6. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, 2. P2 (I9) — Enforce `_preflight_restore_fences` Before `issue_nonce` in `online_preview_with_challenge` (`_maintenance_adapter.py`) (+63 more)

### Community 16 - "KindRegistry"
Cohesion: 0.02
Nodes (114): Cách đọc bảng, 1. Bảng kiểm 11 Lens (`skills/review-lens/SKILL.md`), Quyết định chốt trong plan này, Task 11: Policy store, đối chiếu intent, `trust_generation` và khởi động runtime, Task 12: Retention và tombstone, Task 8: Entry kind có kiểu, ledger, transaction, projection, Intent, PolicySource (+106 more)

### Community 17 - "Path"
Cohesion: 0.07
Nodes (49): SP2-5 · Adapter Claude Code & Codex, xác minh lớp 2 (`NativeHostReceipt`) và diễn tập M1, aggregate_partition_receipts(), _assert_observed_worker_reads(), _build_r42_binding_fixture(), _create_cyclic_link_pair(), _forbidden_io_events(), _init_temp_git_repo(), _make_dir_link() (+41 more)

### Community 18 - "_log_rotate.py"
Cohesion: 0.18
Nodes (14): _finish_shifting(), _is_link_stat(), _map_busy_or_io(), _open_gate(), _parse_state(), _publish_move(), _recover_interrupted_rotations(), _require_non_link() (+6 more)

### Community 19 - "SkillService"
Cohesion: 0.05
Nodes (38): C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of`, C3 — Resource `executable` loss on text-only `skill_patch` & denylist risk classifier gaps, Critical Findings, I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden), I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions, I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`), Important Findings, M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note (+30 more)

### Community 20 - "_scratch_pin.py"
Cohesion: 0.05
Nodes (49): S2-11 F4-a (`#172` Important: Strict Allowlist for Codex JSONL `item.*` & `item["type"]`), S2-11 O9 Output Contract (`#172` Important: Byte/SHA Parity on Stream Persistence & Claude Deadline Child Output Check), S2-12 Exclusive Write Cleanup (`#181` Important: Ownership-Verified Rollback Deletion), S2-19 F2 (`#285` #2 Important `Crash between two durable steps` & `The world outside the daemon`: Immediate Batch Rollback Intent, Held No-Write Backup Handles, & Verified Target Guard), S2-20 F1 (`#289` #1 Important `Concurrency, shutdown and cutoffs` & `The world outside the daemon`: Single-Close Ownership of Win32 Backup Handle `ro_h`), S2-4 F4 (Handle-Pinned Physical Scratch Directory Across Unlink, Stdin Staging, and Spawn), S2-6 C1-a (`#115` Critical: Receipt-Anchored Profile Binding, Required Real-Spawn Binding, Redacted Placeholder Matching, & Kernel Executable Read Lock), S2-6 F3-b (`#115` Important: Standalone Handle-Pinned Scratch Lifetime on Empty `stdin`) (+41 more)

### Community 21 - "1. Summary & Changes Implemented"
Cohesion: 0.03
Nodes (140): 1. Summary & Changes Implemented, Owned Files Verified on Code Commit `5923836`, S2-11 Bounded JSON Parsing (`#172` Minor: Catching `ValueError` Across External/Child `json.loads`), S2-11 C1-a (`#172` Important: Removing Public Unvalidated Seal Creation from `_profile_seal.py`), S2-11 C1-b (`#172` Critical: Probe/Runner `isolated_home_env` & `CODEX_HOME` Isolation Parity), S2-11 M2 (`#172` Minor: Splitting Mutant `74` into Independent `_MAX_BUDGET_TOKEN_DIGITS` (`74a`) & `MAX_BUDGET_TOKENS` (`74b`)), S2-12 Bounded JSON Limits (`#181` Minor: `RecursionError`, Lone Surrogates, & Duplicate Keys), S2-12 C1-a (`#181` Important: Seal-Boundary Verification of `command_argv`, Byte/Pin Parity, & `CODEX_HOME/auth.json`) (+132 more)

### Community 22 - "_server_http.py"
Cohesion: 0.08
Nodes (28): RequestHead, admit_operator_principal(), OperatorRequest, _abort_socket(), _AdmissionRejectedError, _admit_operator(), _extract_bearer_token(), _graceful_close_conn() (+20 more)

### Community 23 - "ResourceDigest"
Cohesion: 0.05
Nodes (91): Important #6 (I8) — Historical Handoff `ReadAck` Replay with `artifact_kind="handoff"`, 5. Important #3 (I8) — Mixed Handoff & Skill `read_acks` Batch Replay, 2. Important #1 (I8) — Scaled Mixed Handoff & Skill `read_acks` Replay (Up to 1,024 ACKs), 2. P1 (I8) — Bidirectional Mixed-Era `read_acks` Verification (`("strip_kind", "add_kind")`), Task 4 · Dispatch, idempotency và deadline state machine, Thứ tự thực hiện 4a–4c, verify_request_hmac(), is_verified_l1_send() (+83 more)

### Community 24 - "approvals.py"
Cohesion: 0.06
Nodes (30): I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`, _commit_proposal_action(), _prepare_enroll(), _prepare_proposal_action(), _prepare_restore(), OperatorService, _checked_on_owner(), _step() (+22 more)

### Community 25 - "os_adapters"
Cohesion: 0.03
Nodes (74): _legacy_commit_gap(), _ack(), _bucket_keys(), _enqueue_hook(), _has_v4_artifact(), _invoke_stream_op(), _legacy_probe_script(), _mk_event() (+66 more)

### Community 26 - "_post_operator"
Cohesion: 0.08
Nodes (24): _call_report(), _doctor_job_states(), _post_operator(), _r9_faulty_server(), _r9_tls_pair(), _call(), test_f1_doctor_launch_failure_releases_slot_ends_job_and_doctor_recovers(), test_f2_doctor_snapshot_is_taken_off_owner_and_holds_no_cas_or_linked_data() (+16 more)

### Community 27 - "prepare_init_recovery"
Cohesion: 0.14
Nodes (15): has_existing_data_artifacts(), InitBootstrapState, _invalid(), _marker_body(), _marker_matches(), _parse_state(), prepare_init_recovery(), require_matching_marker() (+7 more)

### Community 28 - "CallResult"
Cohesion: 0.03
Nodes (21): KernelDeadlineCoordinator, dispatch(), KernelDispatcher, submit_episode_scope(), verify_effective_mcp_auth(), authorize_call_against_snapshot(), _deliver_settled(), enter_commit() (+13 more)

### Community 29 - "sp4_promotion_fixtures.py"
Cohesion: 0.05
Nodes (78): 1. Explicit Scope Notice (`fixture` vs `native`), 2. Repo X / Repo Y 2-Skill Batch Dataset, 3. Before / After State Tables (2-Skill Batch Positive Case), 7. TDD RED, Gates & Self-Contained Behavioral Mutation Receipts, 8. Review Remediation Fix Notes (3-Part Notes) & 11-Lens Check, SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope), Stage-2 Round-11 Fix Notes (`@codex-reviewer` `#146`: Imp #1–#4, M1), Stage-2 Round-11 Imp #3 (Lens 5, 7, 10: O(N) zero-slice in-place wrapper masking with fail-closed nesting cap `_MAX_WRAPPER_PASSES = 6`) (+70 more)

### Community 30 - "CallContext"
Cohesion: 0.04
Nodes (28): 2. Sibling Sweep, Contract dùng chung, KernelToolDomain, PreparedEffect, _prepare_get_artifact(), _prepare_submit_episode(), _apply(), _apply_skill() (+20 more)

### Community 31 - "create_store_backup"
Cohesion: 0.05
Nodes (91): Backup, IntentKind, create_store_backup(), prune_backups(), _rename(), default_expiry(), expire_due(), ExpiryReport (+83 more)

### Community 32 - "SkillStore"
Cohesion: 0.05
Nodes (62): 1. R10-01 · P2 (I10) — Anchor Legacy Markdown Recovery on Known `title` (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R11-01 · P2 (I10) — Evaluate All Candidates Before `expected_title` Anchoring in `extract_sections_strict` (`_kernel_skills.py`), 1. R12-01 · P2 (I10) — Fail-Closed Single-Boundary `## When to Use` Recovery Without Metadata Title Anchoring (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R13-01 · P2 (I10) — Reject Any Second Fence-Balanced Decomposition Across `w_candidates[1:]` (`_kernel_skills.py`, `test_sp3_skill_submission.py`), 1. R14-01 · P2 · I10 — `[1, 0, 1]` 3-Candidate Dual-Split Tests & `w_candidates[1:2]` Mutation Proof (`tests/integration/test_sp3_skill_submission.py`), 1. R15-01 · P2 — Full 5-Field `sections` Dictionary Assertions Across Positive & Partial-Patch Paths (`tests/integration/test_sp3_skill_submission.py`), 1. R18-01 · P2 — Require Explicit Pre- and Post-Activation Status Assertions Across Auto-Activated and Approval-Gated Paths (`tests/integration/test_sp3_skill_submission.py`), 2. R18-02 · P3 — Separate Restore Statements from Pytest-Only Archive Line Ranges (`docs/reviews/2026-12-05-sp3-6-codex-r14..r16-fix-note.md`) (+54 more)

### Community 33 - "TransportTemplate"
Cohesion: 0.07
Nodes (34): Bảng Tiêu Chí A1–A7 Cho Các File Đã Sửa Trên `remediate-runtime-opt`, _artifact(), _binding(), _call_idempotent_with_uncertain_retry(), _canary_evidence(), CapturedMcpSession, _error(), _evidence() (+26 more)

### Community 34 - "inc2_native.py"
Cohesion: 0.12
Nodes (42): test_t9_r03_strict_owner_parsers_and_terminal_facts_consistency(), _check_physical_path(), EvidenceIndex, _is_link_or_reparse(), _load_verified_artifacts(), _opt_port(), _opt_pos_int(), _opt_str() (+34 more)

### Community 35 - "KernelRecord"
Cohesion: 0.05
Nodes (41): cancel(), cancel_batch(), read(), read(), lease(), prune(), retry(), start() (+33 more)

### Community 36 - "Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)"
Cohesion: 0.03
Nodes (76): 3. RED / GREEN / Mutation & Verification Receipts, Baseline & Code Pinned Inputs, Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`), S2-11 F2 (`#172` Important: Pre-Import Code Snapshot, Fail-Closed Missing SHAs, `.pyc` Freshness, & `main()` Locking), S2-12 F2 (`#181` Important: Pre-Import `src/superbrain/**/*.py` Snapshot, `.pyc` Compiled-Code Parity, & `.pyc` Cache Pinning), S2-12 Staging Dir Cleanup (`#181` Minor: Wrapping `main()` Pin Setup Inside `try/finally`), S2-13 F4 (`#202` Important `F2`: `co_exceptiontable` Parity, Pre-Import `.pyc` Deletion Detection & External `PYTHONPYCACHEPREFIX` Pinning), S2-15 F4 (`#241` #4 Important `F2`: Fail-Closed Pre-Import `sys.modules` Guard, All 6 `.pyc` Variants & `opt_level=0`) (+68 more)

### Community 37 - "Path"
Cohesion: 0.09
Nodes (26): _verified_ssh_scratch_dir(), _ensure_scratch_base(), _adapters_with_scratch_base(), _adapters_with_secure_hook(), _clean_subtree(), _grant_inheritable_admin_ace(), _make_wide_dir(), _SecureDirHookPermissions (+18 more)

### Community 38 - "OutboxPermissionsPort"
Cohesion: 0.05
Nodes (59): default_outbox_dir_renamer(), default_outbox_permissions(), OutboxPermissionsPort, merge_acked_ranges(), split_contig_and_sparse(), backfill_binding_digest_if_missing(), binding_row(), bucket_name_for_key() (+51 more)

### Community 39 - ".on_stage_store"
Cohesion: 0.13
Nodes (13): Re-Audit Important #1 — Stale `(11, 8)` / capability expectations & real restore/privacy regressions uncovered by full suite, SP3-6 Re-Audit Findings (`c20c37a..68746c2` -> Next HEAD), Critical Findings, M2 — Stale `owner_id` / `scope` / `repo_key` on `skill_pins` Conflict Update, Minor Findings, SP3-6 Codex Round 1 Remediation — 3-Part Fix Notes (`C1–C3`, `I1–I12`, `M1–M2`), 10. Important #7 (`I1/I2` & `I6` Oracle Gaps) — Real Recovery Fence & Restore-Stage Tests, 9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment (+5 more)

### Community 40 - "test_doctor_fix.py"
Cohesion: 0.02
Nodes (119): Doctor `--fix` (SP1 đợt 4, I4-4), GREEN Verification Gates (Code Commit `600c5ce1225598db129bfbf3b4878dadb203f06c`), 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V1 (P1): Cache Wheel Session-Scoped & Khóa Nội Dung, Global Constraints, Kỹ thuật được phép (chọn theo từng file) (+111 more)

### Community 41 - "test_signer_and_layer2_authority.py"
Cohesion: 0.16
Nodes (24): Review Focus, _ProcessCleanupError, Ctx, _expect(), _intent_count(), _issue(), _KilledBetweenWrites, _message() (+16 more)

### Community 42 - "JobRecord"
Cohesion: 0.07
Nodes (13): InvocationRecord, JobRecord, PolicyAccountingPort, _bounded(), _decoded(), _epoch(), _invocation(), _job() (+5 more)

### Community 43 - "run_gate"
Cohesion: 0.04
Nodes (60): _aggregate_main(), _check_suite_attrs(), _ConfinedDir, _Evidence, EvidenceDirError, _GateIoStatusBlock, _GateIoStatusUnion, _GateObjectAttributes (+52 more)

### Community 44 - "test_i4_vanished_entry_walk.py"
Cohesion: 0.09
Nodes (35): test_r7_control_static_access_denied_at_set_security_fails_closed(), _clean_tree(), _deny(), _DenyLstat, _patch_get_security(), wrapper(), _patch_scandir(), _patch_set_security() (+27 more)

### Community 45 - "KernelBridge"
Cohesion: 0.03
Nodes (64): SubmittedKernelRequest, _coerce_scope_key(), reserve(), KernelBridge, RequestDeadlines, ReservationScopeKey, RequestAuthStatePort, _count_rows() (+56 more)

### Community 46 - "KernelTx"
Cohesion: 0.04
Nodes (51): Finding mới, Ghi chú, Kết luận, Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài, resolve(), admit_source_snapshot(), _commit_delivery(), commit_new_labeled_delivery() (+43 more)

### Community 47 - "test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent"
Cohesion: 0.16
Nodes (24): _CountingStore, _entries(), _expect(), _fail_retry(), _holds(), _invocation(), _job_row(), _lease() (+16 more)

### Community 48 - "test_kernel_native_receipt_contract.py"
Cohesion: 0.06
Nodes (60): 1. Quy tắc xin phép D8 trước khi chạm host thật, 2. Bảng Q4 · Tách biệt kết quả lịch sử T0 và verdict Task 9, 3. Quy trình chuẩn bị môi trường owner và preflight trước probe, 4. Các bước chạy kiểm chứng trên từng host được duyệt (D2 + D3), Checklist kiểm chứng kết nối native · SP1 đợt 2 (Task 9), _build_wheel_probe_and_obs(), _encode_jsonl(), _git_head_sha() (+52 more)

### Community 49 - "test_sp3_skill_restore.py"
Cohesion: 0.05
Nodes (45): 2. R10-02 · P2 (R9-03) — Case A Full Quarantined Subtree, Junction Classification, Broken Symlink & Isolated Nested-Lock Oracles (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits), 3.2 Final GREEN & Static Checks (strictly after final edit `_kernel_skills.py` & restorations), 3.3 4 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically on its target assertion, restored & re-verified PASS), 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, SP3-6 Codex Round 10 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 2. R11-02 · P2 (R9-03) — Root Entry-Type Snapshot, `_UnreadableTarget`, & Non-Mount Reparse Classification (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits) (+37 more)

### Community 50 - "open_runtime"
Cohesion: 0.03
Nodes (108): Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2), Bảo đảm của chính ma trận, Capture Outbox và Ingest (`SP2-2`), Hai điều ghi rõ, Handoff commit và C5 response flush (`SP2-4`), Job, accounting và revoke (SP1 đợt 2, Task 8.3), Kernel daemon, offline migrate và đường request (SP1 đợt 2, Task 8.1–8.2), Ledger (+100 more)

### Community 51 - "_privacy_rules.py"
Cohesion: 0.04
Nodes (37): _compile_policy(), _CompiledPolicy, _count_elements(), _entropy_weights(), _entropy_weights_table(), _exact_json_bytes(), _high_entropy(), _json_bytes_within_cap() (+29 more)

### Community 52 - "DaemonDoctorRunner"
Cohesion: 0.04
Nodes (11): parse_doctor_payload(), DaemonDoctorRunner, _due(), rebind_after_restore(), _PendingSettle, _claim_and_launch_worker(), _commit_completed(), _complete_and_publish() (+3 more)

### Community 53 - "test_paths.py"
Cohesion: 0.15
Nodes (18): default_data_root(), OsPathSafety, _required(), test_default_data_root(), test_default_data_root_missing_variable(), test_inspection_failure_fails_closed(), lstat(), test_linked_ancestor_is_refused() (+10 more)

### Community 54 - "test_capture_envelope_and_privacy.py"
Cohesion: 0.04
Nodes (48): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W4 (P3): Khóa Schema Dict Seed Outbox (`test_capture_envelope_and_privacy.py:991`), _make_spool(), run_hook(), _setup(), test_a_timed_out_native_event_keeps_its_explicit_event_id_through_the_fallback_gap() (+40 more)

### Community 55 - "test_gate_receipt.py"
Cohesion: 0.05
Nodes (67): Fix note · `SP2-958A683-P2` (Loại bỏ prefilter substring thô trước `ast.parse` ở các oracle kiểm tra AST), Task 17: Gate và receipt, build_receipt(), _estimated_file_cost_ms(), InterpreterInfo, parse_collected(), parse_junit(), partition_files() (+59 more)

### Community 56 - "test_t8_review_p01_r3_spellings.py"
Cohesion: 0.05
Nodes (61): _corpus(), _filter(), _long_hit(), _long_miss(), _policy(), _short_twin(), test_n01_n1_64_kib_text_of_many_wrapped_tokens_is_fast(), test_n01_n1_long_fixtures_are_on_the_right_side_of_the_reference() (+53 more)

### Community 57 - "OutboxSpool"
Cohesion: 0.06
Nodes (26): default_outbox_file_lock(), OutboxFileLockPort, _pending_gap_stamp(), OutboxSpool, test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap(), _ev_ack(), _fallback(), _frames() (+18 more)

### Community 58 - "test_i4_r3_remediation.py"
Cohesion: 0.08
Nodes (28): _apply_dh_variant(), _assert_no_rotation_write(), _CountingSupervisor, _data(), _live_writer_epoch(), _logs_state(), _m1(), _r302_inputs() (+20 more)

### Community 59 - "review_profile.py"
Cohesion: 0.04
Nodes (77): R1 F1 (Containment-Required Pass Criterion & Pre-Assignment Suspended Launch), S2-11 Bounded I/O (`#172` Important: Non-Blocking Bounded Pipe Close & Pre-Thread Deadline Start), S2-12 Bounded I/O (`#181` Important: Post-Cutoff `TimeoutExpired` Enforcement & Safe Close-Thread Startup), S2-13 F5 (`#202` Important `Bounded I/O`: Strict `deadline` Cutoff Priority Across Overflow, Decode & Custom `communicate`), S2-1 F1 (Python 3.11 >64 KiB Stdin Pipe Deadlock via Handle-Pinned Temp File), S2-1 F2 (PID-Reuse Protection via `IsProcessInJob`, `_win32_inherited_parent_pid`, & `TerminateJobObject`-Only Termination), S2-1 F6 (Pre-Job Suspended Orphan Cleanup on Capture/Assign Faults), S2-1 M3 (`OSError` Test Grandchild Synchronization & Teardown Tracking) (+69 more)

### Community 60 - "test_t9_gate_job_drain.py"
Cohesion: 0.12
Nodes (16): _win32_close_job(), ApiCall, JobOs, test_already_gone_process_is_not_an_unknown_live_process(), test_empty_job_closes_without_process_waits(), test_handle_close_failure_still_attempts_all_owned_handles_then_refuses(), test_invalid_or_duplicate_process_identity_never_opens_a_handle(), test_job_close_observes_all_processes_beyond_one_win32_wait_group() (+8 more)

### Community 61 - "PrivacyFilter"
Cohesion: 0.06
Nodes (53): Stage-2 Round-7 F5 (Lens 4, 7, 8: Absolute POSIX paths inside Markdown emphasis `**...**`, `*...*`, `~~...~~` & angle brackets `<...>`), build_privacy_corpus_sample(), build_unclosed_private_tail_sample(), build_wire_privacy_sample(), _corpus(), _local_privacy(), PrivacyFilter, apply_skill_privacy_op() (+45 more)

### Community 62 - "test_ledger.py"
Cohesion: 0.09
Nodes (45): counter(), CounterProjection, append_n(), callers_of(), refers(), visit(), capture(), counter_in() (+37 more)

### Community 63 - "test_t9_r02_socket_observation_lifetime_and_post_close_lookup_rejection"
Cohesion: 0.06
Nodes (19): 2. Sibling sweep, Kết quả gate `final-remediate-gate-v9` trên `e9bb521ef` (`--shards 6`, cache wheel lạnh):, _hold_lookup_before_reply(), _event_for(), _held_best_effort(), _held_release(), _tracked_lookup(), _wait_for_sock_lookup() (+11 more)

### Community 64 - "crash_cases.py"
Cohesion: 0.02
Nodes (182): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal2-P2b (P2): Tách Hai Nhánh Envelope Uncertain Theo Đặc Tả §6.5 (`crash_cases.py`, `sp1-crash-table.md`), _context(), test_apply_journal_crash_matrix(), test_case_107_corrupt_backup_halts_rollback_recovery_required(), test_interrupted_rollback_resume_after_crash_through_wheel() (+174 more)

### Community 66 - "_observe_raw_file_io"
Cohesion: 0.04
Nodes (61): Class 2: Cross-Platform `sys.platform` Type Narrowing (`scripts/gate.py`, `test_gate_receipt.py`, `test_apply_backup_mode.py`), _all_pin_probes_blocked(), _extract_nt_object_name(), _fd_final_path(), _is_confined_posix_leaf_open(), _observe_raw_file_io(), _audit_cb(), buffer() (+53 more)

### Community 67 - "test_cas.py"
Cohesion: 0.06
Nodes (52): CAS, Store, _count_ledger_kind(), seed_store(), capture(), policy(), raising(), fn() (+44 more)

### Community 68 - "FakeClock"
Cohesion: 0.02
Nodes (142): 1. R21-01 · P3 — Verify Pre/Post Revision Title and All Five Section Keys Across `OperatorService` and Sibling Positive Activation Branches (`tests/integration/test_sp3_skill_submission.py`), 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle, create_store_tls(), build_default_handoff_domain(), is_trusted_bootstrap_issuer(), compute_session_ref(), _policy_v5(), apply_policy_v5() (+134 more)

### Community 69 - "merger.py"
Cohesion: 0.14
Nodes (22): check_clean_text(), digest_json_value(), invalid_config(), revision_conflict(), merge_json_slices(), remove_json_slices(), _set_key_path(), merge_json_multi_keys() (+14 more)

### Community 70 - "SkillRevisionView"
Cohesion: 0.03
Nodes (52): C3 — `l1_ref` Quarantine Gaps Across Selection, Search, Delivery, Read, Pin & Restore, I5 — Selection vs Delivery & Commit Eligibility Divergence, Important #2 (I1/I2) — Unified Repo Policy Enforcement Across Online Activation and Recovery, Important #3 (`reject_skill_op`) — Durable Grant & Crash Recovery for Proposal Rejection, 2. Critical #2 (Rejection Grant Fence) — Explicit `grant_action` Discriminator (`POLICY_V10`), 8. Important #6 — Crash Matrix, Recovery Conflict Semantics & Rejection Crashpoints, skill_proposal_json(), activate_skill_op() (+44 more)

### Community 71 - "db_of"
Cohesion: 0.06
Nodes (20): Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`), Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission, Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay, Important #9 (I11) — `context_budget_tokens` Enforcement on Replay Renders, Important Findings, 4. Important #2 (I7) — Immutable Outcome Checkout Provenance, 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle, SkillUsageServiceMixin (+12 more)

### Community 72 - "test_kernel_receipts.py"
Cohesion: 0.07
Nodes (53): Task 8 · Fault injection và full gate, _ended_or_retried(), totals(), ack(), artifact_args(), attempt_binding(), attempts(), _binding_row() (+45 more)

### Community 73 - "canonical_json"
Cohesion: 0.03
Nodes (70): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — Header L1/L2 Must Carry Committed `agent_ref` and `observed_ref`, Finding 2 (P2) — L2 `revision_history` Must Include Causal Prior Revisions Within 256 KB Budget Across Restores (+62 more)

### Community 74 - "test_durable.py"
Cohesion: 0.09
Nodes (37): DurabilityTier, DurablePublisher, assert_io_error(), publisher_with(), raising(), staged(), test_disk_full_maps_to_storage_full(), test_durability_never_raises_on_symlink_loop_in_onedrive_path() (+29 more)

### Community 75 - "stat"
Cohesion: 0.01
Nodes (201): 1. Điểm vào, 2. Năm mặt kiểm, 3. Phạm vi và giới hạn, 4. Bằng chứng, Bàn giao I4 → SP2-5 · Năm mặt kiểm M1, host_platform(), _as_list(), check_daemon() (+193 more)

### Community 76 - "kernel_job_service"
Cohesion: 0.02
Nodes (125): ContinuityWorkerCoordinator, _parse_iso_utc(), StagedKernelStore, JobExecutor, _cells_containing(), _create_loop_cfg(), _ev(), _open_rt() (+117 more)

### Community 77 - "reopen_kernel_job_runtime"
Cohesion: 0.04
Nodes (81): compute_harness_config_digest(), read_daemon_config(), run_doctor(), reconcile_harness_layer2_in_policy(), CaptureBatchCommand, test_a_failed_apply_on_the_approval_path_is_retried_by_the_next_check_on_any_path(), _busy_once(), test_a_failed_downgrade_apply_is_retried_while_the_daemon_serves() (+73 more)

### Community 78 - "test_i4_r7_leased_payload_settlement.py"
Cohesion: 0.14
Nodes (16): serve_and_finalize(), _break_payload(), _doctor_payload(), _durable(), _failing_blob_open(), _lease_and_resolve(), _row(), _seed() (+8 more)

### Community 79 - "execute_prepared_review"
Cohesion: 0.06
Nodes (35): Dataset Summary (Exact Bytes & Runner Invocation Counts), Round-6 M3 (`Minor` — Lens 11: Align `excl-after-last-call` Matrix Row With `last_verified_model_call_seq=12`), Stage-2 F6 (`Important` — Lens 10: Unshadowed Retry Regression Tests), _assert_no_internal_metadata(), test_approved_new_recipient_filters_each_source_lineage(), test_discard_authority_and_lineage_acl_guards_unshadowed(), test_exclusion_matrix_and_positive_twin_capture_exact_bytes(), test_missing_target_profile_and_zero_eligible_fallback_contract() (+27 more)

### Community 80 - "SignerRecord"
Cohesion: 0.07
Nodes (28): 4. Canonical Batch Promotion Manifest: `spec_locked` vs `pending_§19`, _check_approval_envelope(), _format_preview_payload(), challenge_from_issued(), diff_to_json(), parse_offline_approval(), verify_backup_signer_record_dr(), verify_ssh_proof() (+20 more)

### Community 81 - "LineageRef"
Cohesion: 0.06
Nodes (36): I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub, Behavioral Mutation Receipts (Bug-Proof Testing), Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution, Critical Findings, Minor #1 (`docs sync`) — Aligning SP3 Crash Matrix with SP1 `skill_activation_grants`, Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment, Minor Findings, SP3-6 Codex Round 2 Remediation — 3-Part Fix Notes & Mutation Receipts (+28 more)

### Community 82 - "DeferredCallbackFuture"
Cohesion: 0.10
Nodes (18): collect_deferred_callbacks(), DeferredCallbackFuture, _invoke_user_cb(), is_collecting_deferred_callbacks(), _make_future_cbs_thunk(), _run(), noop_thunk(), safe_cancel() (+10 more)

### Community 83 - "permissions.py"
Cohesion: 0.07
Nodes (21): _permission_guard(), _allowed_aces(), _ancestors(), _current_user_sid(), _decode_allowed_aces(), _inspect_error(), _is_reparse_or_link(), _iter_non_link_paths() (+13 more)

### Community 84 - "test_remediation_i2_t3_lineage.py"
Cohesion: 0.13
Nodes (42): binding_lineage_ref(), field_path_digest(), LabeledDelivery, KernelWorkspaceStore, test_labeled_delivery_requires_unique_and_disjoint_field_digests(), partial(), _artifact(), _assert_structural_uniqueness() (+34 more)

### Community 85 - "test_t9_client_sighting.py"
Cohesion: 0.08
Nodes (40): _closure_fn(), _conn_state(), hooks(), _make_fake_iphlpapi(), _make_fake_proc(), _next_tick(), _patch_libproc_cdll(), _safe_identity_hooks() (+32 more)

### Community 86 - "test_cas_gc.py"
Cohesion: 0.12
Nodes (21): GcReport, blob_file(), _Busy, gc_once_before_first_hold(), GcRace, hold(), store(), test_gc_between_put_of_aged_existing_blob_and_hold_never_leaves_dangling_ref() (+13 more)

### Community 87 - "schema.py"
Cohesion: 0.09
Nodes (45): ensure_readable(), initialize(), connect(), test_policy_backup_round_trip_and_corruption(), verify_then_damage(), checkpoint_and_remove_wal(), make_db_with_meta(), pragma() (+37 more)

### Community 88 - "test_i2_close_01_wire_replay.py"
Cohesion: 0.04
Nodes (55): 1. P1 (I8) — Canonical Default Handoff `artifact_kind` & `k=1` Outlier Verification (`wire.py`, `idempotency.py`), _base_mode_for_item(), compute_canonical_payload_hmac(), compute_idempotency_key_hash(), compute_request_hmac(), is_idempotency_expired(), _match_k1_read_ack_outlier(), _split_read_acks_envelope() (+47 more)

### Community 89 - "test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises"
Cohesion: 0.06
Nodes (53): SourceIdentity, build_perf_receipt(), evaluate_cold_client_probe(), evaluate_privacy_probe(), evaluate_warm_prepare_probe(), main(), _measure(), nearest_rank_percentile() (+45 more)

### Community 90 - "BoundedJsonWorker"
Cohesion: 0.10
Nodes (5): BoundedJsonWorker, WorkerFailure, _Probe, _process_gone(), _spawn()

### Community 91 - "Runtime"
Cohesion: 0.14
Nodes (51): Task 3 · Workspace identity, privacy và lineage, resolve_binding(), WorkspaceSelector, Runtime, StoreWorkspaceMirror, dan(), _desc(), _entries() (+43 more)

### Community 92 - "_wire_handoff.py"
Cohesion: 0.09
Nodes (36): C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads, check_utf8_strict(), render_skill_md(), check_wire_keys(), _require_dict(), require_nonempty_wire_text(), _require_unique_opaque_id_list(), _validate_closed_change() (+28 more)

### Community 93 - "test_loopback_frames.py"
Cohesion: 0.05
Nodes (28): FramedReader, _has_forbidden_ctl(), HttpFramingError, _remaining_seconds(), ResponseHead, _SilentRequestParser, _validate_framed_headers(), _validate_header_line() (+20 more)

### Community 94 - "_kernel_jobs.py"
Cohesion: 0.06
Nodes (24): Bản đồ file và phụ thuộc, Phạm vi và handoff, Review Focus, SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan, T0 · Spike native trước khi chốt transport và schema, Task 5 · Durable jobs và recovery, Task 9 · Native connection và bàn giao đợt 2, Ánh xạ §20 và điều kiện đóng (+16 more)

### Community 95 - "test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses"
Cohesion: 0.04
Nodes (10): test_auth_invalidation_fences_release_and_queued_call(), _hold_owner(), test_burst_start_failure_with_blocking_standby_callback_still_settles_sibling_futures_before_callback_release(), _stop_1(), _stop_2(), test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses(), _run_case(), _on_internal_done() (+2 more)

### Community 96 - "JsonValue"
Cohesion: 0.02
Nodes (78): 3.6 Đặc tả Schema Wire Canonical `mcp-tools-v2.json` cho SP3-1 (`proposed_pending_review`), Finding A — Task Scope Resolution on C5 ReadAck (`record_projected_read_acks`), R4-02 · P2 · Server chọn contract `ReadAck` theo `attempt.artifact_kind` đã lưu, I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking, render_current(), _scope_action_for_stored(), _render_delivery(), _render_episode() (+70 more)

### Community 97 - "_win_atomic_append_no_follow"
Cohesion: 0.17
Nodes (12): Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`), _ByHandleFileInfo, _win_atomic_append_no_follow(), _win_rollback_partial_append(), _WinOverlapped, _OffsetUnion, _OffsetStruct, _hard_exit() (+4 more)

### Community 98 - "restore_store"
Cohesion: 0.02
Nodes (148): Restore bước 7 và drain (SP1 đợt 3, I3-4), 5.1 Thứ tự phụ thuộc với SP1 Đợt 3 (`I3`), 1. Ma trận Restore đa kho & Epoch (`SP3-2`, ca §20 số 83, 84, 96), 2. Ma trận Version Fence (`SP3-2` / `SP3-6`, Review Lens #3), 3. Danh mục Crashpoint thực thi SP3-2 / SP3-3 (đồng bộ `docs/design/sp1-crash-table.md`), SP3 Restore, Version Fence & Crash Matrix (Thiết kế SP3-0), 1.3 Kiểm kê điểm nối (seam) trên SP2-5 (`6cba78a`) và hai mở rộng cần cho SP3, 3.5 Quy tắc `SkillPin`, `adopt` và vòng đời dấu mất pin (§8.8, ca 84, 96, 99 — `spec_locked` + `proposed_pending_review`) (+140 more)

### Community 99 - "SkillRef"
Cohesion: 0.08
Nodes (57): 6. Variant Merge, Delivery Binding, Project-Content Sweep, and Parameterized §19 Thresholds, Stage-2 Round-10 F2-adj (Lens 6, 7, 8: Verify evidence `(owner_id, repo_id, kind, digest)` identity pinning inside `_has_restricted_lineage`), Stage-2 Round-11 Imp #1 (Lens 2, 4, 6: Verify live `repo_policies` owner in `record_usage` / `_verify_receipt_binding` & prune grants in `register_repo`), Stage-2 Round-4 F1 (Lens 4, 7, 10: Delivery-read verification required for usage attribution & dormancy refresh), RepoPolicy, _record_delivery_usage(), _run_clean_content_through_gate(), _setup_default_group_with_evidence() (+49 more)

### Community 100 - "Inc2ChildProcess"
Cohesion: 0.11
Nodes (5): test_t9_r05_inc2_child_suspended_spawn_and_early_launcher_exit_cleanup(), ChildOutcome, Inc2ChildProcess, test_posix_cleanup_cannot_signal_unowned_inner_process(), test_posix_cleanup_verifies_its_direct_child()

### Community 101 - "test_remediation_c01_r4_reading_leftovers.py"
Cohesion: 0.16
Nodes (21): assert_refused_without_replacement(), lose_brain_db(), main_file_only(), published_store_without_marker(), recovered(), test_an_intent_committed_only_in_the_policy_wal_blocks_a_lost_main_db(), test_the_published_marker_committed_only_in_the_policy_wal_blocks_a_lost_main_db(), commit_in_wal_then_crash() (+13 more)

### Community 102 - "Path"
Cohesion: 0.09
Nodes (34): _build_event(), _build_policy_restore(), _build_quarantined_event(), _build_restore(), _build_runtime(), capture(), check_epoch(), check_event_held() (+26 more)

### Community 103 - "test_kernel_privacy.py"
Cohesion: 0.08
Nodes (45): project_manual_submission(), _apply(), _assert_no_canary(), _assert_safe_error(), _StepClock, test_acronym_and_digit_word_boundaries_split_sensitive_keys(), test_adversarial_inputs_stay_within_local_budget(), test_aws_access_key_id_is_redacted() (+37 more)

### Community 104 - "test_t8_closure_privacy.py"
Cohesion: 0.09
Nodes (40): _boundary_us(), _check_near_misses(), _check_patterns_redacted(), _components(), _concrete_component(), _corpus(), _entropy_failures(), _filtered() (+32 more)

### Community 105 - "ArtifactSendAttempt"
Cohesion: 0.08
Nodes (4): ArtifactSendAttempt, SendAttemptCompletion, KernelSendAttemptPort, _FailingReadAttemptPort

### Community 106 - "reopen_kernel_job_runtime"
Cohesion: 0.01
Nodes (314): merge_json_keys(), SharedConfigMergerAdapter, reconcile_and_classify_journals(), RecoveryReport, TargetWriteInput, RiskResource, decode_journal(), encode_journal() (+306 more)

### Community 107 - "1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`)"
Cohesion: 0.22
Nodes (8): 1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`), 2. R17-02 · P3 — Separate Revert Receipts Cleanly from Post-Revert Pytest Citations Across R14/R15/R16/R17 Fix Notes, 3.1 Provenance & Mutation FAIL Run (`mutants_r18.log:1-98`), 3.2 Logged Revert & Status Verification (`mutants_r18.log:100-109`), 3.3 Post-Revert Pytest GREEN Run (`mutants_r18.log:111-122`), 3. Isolated `Mutant R17-01` Full-Provenance Receipt (`mutants_r18.log`), 4. Final GREEN & Static Checks (strictly after final code/test edit & restoration), SP3-6 Codex Round 17 Remediation — 3-Part Fix Notes & Full-Provenance Mutation Receipt

### Community 108 - "test_gate_time_budget.py"
Cohesion: 0.09
Nodes (29): default_pytest_shards(), ClockRunner, gate_run(), test_attempt_evidence_records_every_step_source_host_and_outcomes(), test_evidence_write_failure_exits_non_zero_with_a_reason_on_stderr(), test_gate_defaults_to_expected_platform_shard_cap(), test_locked_drift_is_refused_and_its_output_is_kept(), test_missing_and_unparseable_junit_have_different_reasons() (+21 more)

### Community 109 - "2026-11-26-sp2-4-review-cbd9bf7-fix-note.md"
Cohesion: 0.18
Nodes (10): 1. Invariant, 1. Invariant, 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and New Surface), 3. Lens Table (Audited on Both Repaired and New Surface), Finding 1 (P1) — Replay ACK `writer_status` vs. Live Fence Equality, Finding 2 (P1) — `prepare_task` Privacy Filtering on `description` Before Goal Blob Staging (+2 more)

### Community 110 - "Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan"
Cohesion: 0.04
Nodes (46): 2. Kết Quả Cân Chỉnh Task 5 (`scripts/gate.py` `_HEAVY_FILE_COST_MS`), 3. Đối Chiếu T01–T50 và Bảng Nghiệm Thu A1–A7 (Số Liệu Thật `claude-r11-diag` -> `diag-remediate-v11`), 4. Kết Quả Gate Đã Đo Trên `5ee4f35` Và Bước Nghiệm Thu Sau Vá W3, Báo Cáo Khắc Phục Kiểm Tra Độc Lập & Đo Lường Thực Tế (`remediate-runtime-opt`), Bước tiếp theo ngay sau commit vá AST prefilter:, Kết quả 4 lượt gate trên commit sạch `4f5138c` (`final-remediate-gate-v7`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `5ee4f35` (`final-remediate-gate-v6`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `b289f87` (`final-remediate-gate-v8`, cache wheel lạnh, `--shards 6`): (+38 more)

### Community 111 - "LoopbackServer"
Cohesion: 0.08
Nodes (13): Đã hoàn thiện trong kernel SP1 đợt 2, 3. Lens table, _abandon_reply_future(), _accept_loop(), _conn_worker(), _handle_capture_batch(), _reject_non_mcp_tool_token(), _release_conn() (+5 more)

### Community 112 - "test_remediation_c08_gate_environment.py"
Cohesion: 0.09
Nodes (31): acceptance_paths(), assess_environment(), collect_environment(), assess(), EnvironmentFacts, facts(), FakeProbe, gate_with_environment() (+23 more)

### Community 113 - "test_t9_libproc_client_pid.py"
Cohesion: 0.09
Nodes (24): _client(), _fake_proc(), _FakeLibproc, _fdinfo(), _lookup(), _lsof(), _on(), _patch_libproc_cdll() (+16 more)

### Community 114 - "PolicyAccountingMixin"
Cohesion: 0.12
Nodes (11): accounting_schema_ready(), AccountingInvocationRecord, AccountingLockRecord, canonical_decimal(), _committed_sum(), _decode_inv(), _decode_lock(), _is_month_period() (+3 more)

### Community 116 - "test_remediation_c08_r6_root_itself.py"
Cohesion: 0.15
Nodes (23): test_a_trusted_shared_root_below_a_linked_ancestor_remains_accepted(), test_an_absent_root_below_a_regular_file_is_not_accepted(), test_an_ordinary_vietnamese_space_path_remains_accepted(), test_forbidden_windows_raw_syntax_is_not_admitted(), environment_of(), grant(), path_entry(), reasons_naming() (+15 more)

### Community 117 - "OwnerSession"
Cohesion: 0.08
Nodes (5): _DoctorOwnerSession, OwnerSession, _run_capture(), _bg(), _on_ready()

### Community 118 - "_drive"
Cohesion: 0.07
Nodes (21): _assert_no_ok_sample_with_foreign_span(), _Clock, _drive(), _foreign(), _full(), _Harness, _run_on(), test_r5_failed_response_never_yields_an_ok_sample_under_overlap() (+13 more)

### Community 119 - "_evaluate_candidate"
Cohesion: 0.13
Nodes (24): 12. Stage-2 Round-6 Codex Finding Remediation Notes (3-Part Fix Notes for `#72`), 6. Overall 11-Lens Check (`skills/review-lens/SKILL.md`), Finding F2 (`Important` — Lens 10 + Lens 6 + Lens 11), Round-10 M2 (`Minor` — Lens 10: Independent Tests & Single-Fault Mutants for `appr.approved` & `appr.revoked` Bools), Round-3 F7 (`Important` — Lens 6: Verify Both `owner_id` AND `repo_id` on `RepoPolicy`), Round-5 F1 (`Important` — Lens 5 & 8: Post-Scan Confirmation of All Selected Items' ACLs, Quarantine, Egress, & Approval), Round-6 M1 (`Minor` — Lens 7 & 10: Identity Checks on `StrEnum` Fields (`declared_exposure` & `SessionRecord.state`)), Round-6 M4 (`Minor` — Lens 5 & 11: Consistent SQLite Snapshot Contract for `ReviewPolicyStoreView` & Late Own-Repo Egress Recheck) (+16 more)

### Community 120 - "FixturePromotionStore"
Cohesion: 0.11
Nodes (13): Stage-2 Round-12 Imp #4 (Lens 1, 5, 10: Make `FixturePromotionStore.register_repo` validate inputs atomically before mutating state), Stage-2 Round-2 F7 (Lens 4, 6, 10: Delivery `task_id` binding, §20 case 99), Stage-2 Round-5 F1 (Lens 4, 6, 10: Server-issued 1-to-1 `ServedReceiptRecord` & temporal read ordering), Stage-2 Round-6 F2 (Lens 5, 6, 8, 10: `principal_id` authentication & server `served_at` dormancy attribution), Stage-2 Round-6 F4 (Lens 4, 6, 7: Threshold config bounds `< 1`/`bool` & live store policy enforcement), Stage-2 Round-8 F1 (Lens 2, 4, 6: Freeze `OWNER` ReadAck admission at `record_usage` time & retain already-admitted `read_ack_id`s across revoke/quarantine/dormancy), Stage-2 Round-8 F2 (Lens 2, 4, 8, 10: Enforce revocation by `rec.ref.digest` across revisions/epochs/`skill_id`s & test unpinned `OWNER` default directly), Stage-2 Round-9 F1 (Lens 2, 4, 6: Deduplicate `record_usage` by authenticated `event_id` across `OWNER` and `PROJECT` ledgers) (+5 more)

### Community 121 - "test_i4_r6_job_payload_holder.py"
Cohesion: 0.15
Nodes (19): _ans(), _apply_mutation(), _assert_refused(), _health_tls(), _job_holds(), _job_state(), _lookup_names(), _mutate() (+11 more)

### Community 122 - "CaptureFixture"
Cohesion: 0.11
Nodes (22): assert_refused_attempt(), clean_environment(), cli_or_fail(), gate_cli(), load_attempt(), test_cli_rejects_a_zero_shard_count_before_starting_the_gate(), test_cli_shards_one_retains_the_serial_attempt_contract(), test_each_run_gets_its_own_attempt_dir_and_a_legacy_receipt() (+14 more)

### Community 123 - "test_win32_job_object_lifecycle_and_non_win32_graceful_noop"
Cohesion: 0.06
Nodes (21): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W3 & Rereview P2 (P2): Oracle Kill Tiến Trình, Job Object & Process Group (`test_gate_receipt.py`), _kill_tree(), run(), _win32_assign_job(), _cleanup_exact_processes() (+13 more)

### Community 124 - "UsageRecord"
Cohesion: 0.06
Nodes (24): usage_descriptor(), UsageRecord, WorkerUsage, JobContext, JobHandlerError, _failing_continuity_handler(), _expect(), _job_row() (+16 more)

### Community 125 - "ContentStore"
Cohesion: 0.07
Nodes (7): Kỹ năng, kiểm duyệt và kích hoạt (`SP3-3`), F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7), active_held_digests(), ContentStore, _meta_text(), read_held_blob_or_none(), _verify_enforced()

### Community 126 - "test_outbox_durability_and_limits.py"
Cohesion: 0.07
Nodes (33): Task 1: Ổn định các test đang fail hoặc chập chờn dưới tải, _clean_env(), _mk_event(), _mk_gap(), test_ack_is_durable_and_unknown_sequences_are_safe(), test_enqueue_and_read_pending_are_detached_from_caller_mutation(), test_enqueue_rejects_non_record_objects(), test_enqueue_survives_immediate_os_exit_after_commit() (+25 more)

### Community 127 - "PermissionGuard"
Cohesion: 0.17
Nodes (23): PermissionGuard, guard(), secured_file(), test_ancestor_with_only_add_file_for_users_is_accepted(), test_ancestor_with_takeover_right_for_users_is_reported(), test_everyone_ace_is_reported(), test_fake_clock_advances_and_sets(), test_foreign_owned_ancestor_with_safe_looking_dacl_is_reported() (+15 more)

### Community 128 - "test_i4_a1_a2_job_lifecycle.py"
Cohesion: 0.04
Nodes (55): find_active_doctor_job(), _assert_clean_stop(), _assert_periodic_schedule_settled(), _attach_owner_wait_spy(), _complete_direct_startup(), _direct_runner(), _enqueue_jobs_on_owner(), _seed() (+47 more)

### Community 129 - "utc_timestamp"
Cohesion: 0.04
Nodes (83): Finding B — Architecture Layer Boundaries (`ports` / `storage` vs `domain`), 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `prepare_task` Degraded Codes for `discover` and `work`, SP2-4 Review Fix Note (`9c4c738` -> Remediation Round 3), 2. Sibling Sweep, 1. Invariant (+75 more)

### Community 130 - "Path"
Cohesion: 0.23
Nodes (4): _init_store_with_tls(), _ReadOnlyPublisherProxy, _ro_db(), _ssh_signer_key()

### Community 131 - "test_operator_doctor_report_state_change_between_phase1_and_phase3"
Cohesion: 0.10
Nodes (19): _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _init_store_with_tls(), _ReadOnlyPublisherProxy, _ro_db(), _run_online_restore(), _running_serve() (+11 more)

### Community 132 - "storage/test_remediation_i2_os01.py"
Cohesion: 0.09
Nodes (24): PlatformTraits, _assert_traced_durability_pragmas(), _build_uncheckpointed_wal_root(), reset_wal_without_shm(), _find_snapshot_connection(), _install_sqlite_tracer(), tracing_connect(), _make_probe_apply() (+16 more)

### Community 133 - "TransportHarness"
Cohesion: 0.05
Nodes (13): _call_tool(), _capture_event_row(), _operator_call(), _dead_letter(), fail(), next_item(), SyntheticJobError, replies_done() (+5 more)

### Community 134 - "ApprovalMessage"
Cohesion: 0.01
Nodes (192): Stage-2 Round-2 F1 (Lens 3, 5, 6: Server-issued challenge binding, strict expiry, policy version & store fences), Stage-2 Round-3 F1 (Lens 3, 6, 10: Wire round-trip approval canonical ordering), Bản đồ file và hợp đồng dùng chung, Global Constraints, I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash, I3-1 · Signer, cổng duyệt ba lớp và khởi tạo kho (`brain init`), I3-2 · `ChangeProposal`, hợp nhất file dùng chung và publish theo `ApplyJournal`, I3-3 · Hướng phục hồi (`direction`), `recovery_grant` và ma trận điểm crash từ wheel (+184 more)

### Community 135 - "verify_backup"
Cohesion: 0.12
Nodes (19): _fail(), _has_table(), _high_water(), _integrity(), _query(), _roots(), _schema_info(), _trust_generation() (+11 more)

### Community 136 - "worker_rules.py"
Cohesion: 0.11
Nodes (13): execute_continuity_refresh_payload(), _extract_command_text(), _extract_edited_file_paths(), extract_observed_summary(), _invalid(), _parse_iso_utc(), _require_aware_utc(), should_schedule_refresh() (+5 more)

### Community 137 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.10
Nodes (23): _both_paths(), _expand_class(), _filtered(), _fixed_token_failures(), fixed_token_samples(), _key_value_cases(), key_value_names(), test_r2_added_fixed_token_shape_is_redacted() (+15 more)

### Community 138 - "Runbook · `brain doctor`"
Cohesion: 0.22
Nodes (8): 1. Chế độ chạy, 2. Đọc báo cáo, 3. Thao tác sửa an toàn, 4. Chạy nền, 5. Xử lý sự cố, 6. Bằng chứng nghiệm thu, Mẫu output đã lọc (`brain doctor --config <ABS> --json`), Runbook · `brain doctor`

### Community 139 - "Path"
Cohesion: 0.10
Nodes (17): init_store(), compute_init_request_digest(), _f3_request(), _fail_marker_write(), boom(), test_f3_completed_and_user_owned_stores_refuse_init_without_mutation(), test_f3_foreign_byte1_stage_file_never_deleted_by_other_init(), test_f3_foreign_marker_and_stage_siblings_refused_without_mutation() (+9 more)

### Community 140 - "_install_loopback_server_hooks"
Cohesion: 0.10
Nodes (28): _before(), _format_host_header(), _install_loopback_server_hooks(), _flush(), _lookup_state_for_socks(), _make_graceful_close_tap(), _tap_graceful_close(), _make_sock_close_tap() (+20 more)

### Community 141 - "test_t8_review_w01_private_equivalence.py"
Cohesion: 0.11
Nodes (27): _blank(), _corpus(), _filtered(), _marker(), _new_phase(), _old(), _old_private(), _OldReject (+19 more)

### Community 142 - ".test_shutdown_drains_with_one_grace_and_closes_transport"
Cohesion: 0.09
Nodes (3): mock_fail_start(), mock_server_init(), _stop_on_ready()

### Community 143 - "test_remediation_i2_t4a.py"
Cohesion: 0.13
Nodes (27): _auth_for(), _build_r02_plan(), _clone_closed_data_root(), _ctx_for(), _desc(), _expect_err(), _expect_ok(), FakeObserver (+19 more)

### Community 144 - "_skill_ops.py"
Cohesion: 0.04
Nodes (41): Stage-2 `#2` [Important] — Store Restore Live-Task Verification (§8.10:905) & `succeeded_*` > `history_unknown` Precedence (§8.10:903), C2 — Marking superseded heads `dormant` breaks pinned historical revisions, C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths, I7 — Unguarded `SkillStore._read_conn()` inside active `KernelTx` write transactions, Re-Audit Minor #1 — Pending `OWNER -> PROJECT` parent head validation & uniform `variant_of` conflict handling, I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills, I3 — Missing Transactional CAS Closure Verification Before Head Flip, SkillRef (+33 more)

### Community 145 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.13
Nodes (27): test_p01_r2_glob_edge_near_miss_stays_with_a_blocked_twin(), test_p01_r2_glob_edge_pattern_is_enforced_next_to_the_shipped_defaults(), test_p01_r2_glob_edge_pattern_is_enforced_under_every_wrapper_combination(), test_p01_r2_glob_edge_token_is_redacted_and_keeps_the_other_wrappers(), test_p01_r2_glob_edges_need_a_kept_wrapper_character(), _apply(), _check(), _components() (+19 more)

### Community 146 - "submit_episode"
Cohesion: 0.02
Nodes (111): 1.1 Bản đặc tả đã tham chiếu, 1.2 Ghim các nhánh & SHA tham chiếu, 1.4 Đầu mối phối hợp file dùng chung (sau khi ghim baseline SP2), 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6), 2.1 Định nghĩa vận hành trước khi đo, 2.2 Ba thí nghiệm O11 (trạng thái thực thi: `not_run`), 2. Giao thức thực nghiệm O11 và trạng thái hiện tại (SP3-0 mục 1–4), 3.1 Giới hạn kích thước UTF-8 và cấu trúc skill (`proposed_pending_review`) (+103 more)

### Community 147 - "test_t9_checkout_spelling.py"
Cohesion: 0.12
Nodes (13): _FakeFs, __init__(), inode(), _fold(), _install(), _Node, _spelling(), test_a_symlink_entry_is_never_chosen() (+5 more)

### Community 148 - "_safe_hooks"
Cohesion: 0.06
Nodes (22): _arm_premove_io_error(), _probe_fail_premove(), test_t9_r05_win32_descendant_snapshot_pin_rejects_recycled_child_occupant(), _wrapped_prep(), __getattr__(), test_unrelated_process_creation_reads_cannot_cost_the_live_fd_sighting(), advance_close_on_unrelated_stat(), open_file() (+14 more)

### Community 150 - "_policy_skills.py"
Cohesion: 0.06
Nodes (36): 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit, 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof, 4. P2 (C1) — Bounded Integer Parsing for `main.meta.schema_version` (`> 18` Digits / `ValueError`), 7.1 Original RED (observed on Round 6 tests BEFORE any `src/` or `schemas/` edits), 7.2 Observed GREEN & Static Checks (after all fixes & `I9` test enhancements), 7. Observed RED -> GREEN & Isolated Code Mutation Check Receipts, SP3-6 Codex Round 5 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, _policy_v10() (+28 more)

### Community 151 - "InstalledMcpPipeSession"
Cohesion: 0.06
Nodes (18): _extract_mcp_structured(), _invoke_wheel_shim_health(), test_native_workspace_transition_rejects_stale_shim_and_scope(), test_owner_driver_revoked_stamp_error_logging_and_cutoff_cleanup(), test_two_concurrent_live_shims_same_repo_checkouts_replaced_root_and_reused_pid(), test_wheel_probe_builder_avoids_toctou_when_owner_jsonl_grows_mid_build(), _append_concurrent_event(), _utc_now_z() (+10 more)

### Community 152 - "SkillReviewService"
Cohesion: 0.04
Nodes (37): 1. Architecture Summary (`SP4-1`), 2. Stage-1 Review `#308` 3-Part Fix Notes (`#1`–`#7`), Finding `#3` [Important] — Auto-Scan W2 Eligibility After `discarded` & Starvation-Free Keyset Pagination, Finding `#4` [Important] — Fenced Terminal Window Transitions, Atomic In-Tx Marker Guard & `ProviderInvocation` Parity, Finding `#5` [Important] — Principal Ownership, Credential Revocation & Scope ACL Enforcement Across All Entrypoints, Finding `#7` [Minor] — Multi-Segment Exposure Deduplication & `filtered handoff` Doc Scope Alignment, SP4-1 Unified Skill Review Admission, Shared Store v14 / Policy v11 Foundation & Stage-1 Fix Notes (`2026-12-07`), build_wire_seam() (+29 more)

### Community 153 - "review_input.py"
Cohesion: 0.06
Nodes (37): 16. Stage-2 Round-10 Codex Finding Remediation Notes (3-Part Fix Notes for `#108`), 1. Owned Deliverables, 2. Outbound Canonical Projection, Window Digest Contract & Internal-Only Metadata, Round-10 F1 (`Important` — Lens 4, 7 & 9: Distinct `policy_read_failed` + Static `diagnostic_code` on Post-Run Fallback Read Errors), Round-10 M1 (`Minor` — Lens 4 & 7: Validate `require_event_refs` Before `dict.fromkeys` in `dedup_event_refs`), Round-5 F2 (`Important` — Lens 5, 6 & 8: Immutable Pre-ACL Content Snapshot & Alias Detachment), Round-5 M1 (`Minor` — Lens 6 & 7: Strict `ExposureEvidence` Typing in `ReviewCandidateItem` & `_evaluate_candidate`), Round-6 F1 (`Important` — Lens 6 & 8: Require `source_ref.kind == "event"` Across All `event_refs`, `source_refs`, & `material_refs` Paths) (+29 more)

### Community 154 - "test_remediation_c08_r2_real_probe.py"
Cohesion: 0.13
Nodes (16): assert_ancestor_problem_is_a_reason(), fake_token_api(), windll(), FakeAdvapi32, _Function, independent_app_container_query(), insecure_parent(), problems() (+8 more)

### Community 155 - "test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper"
Cohesion: 0.20
Nodes (5): _hook_strings(), test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper(), _check_tamper(), _mut_json(), _fn()

### Community 157 - "test_t8_review_r01_path_enforcement.py"
Cohesion: 0.15
Nodes (3): _Glob, _glob_units(), _unit_regex()

### Community 158 - "test_i4_r8_doctor_integrity_settle.py"
Cohesion: 0.10
Nodes (23): blob_path(), _blob_bytes_for_digest(), test_f8_5_doctor_report_and_doctor_run_hide_exception_text_and_paths(), _blocked_report(), _run(), _break_blob(), _durable(), _err_code() (+15 more)

### Community 159 - "test_i4_r8_blob_verify_transient.py"
Cohesion: 0.18
Nodes (14): retry_backoff(), _failing_blob_open(), _lease_and_resolve(), _payload(), _release(), _row(), _run_generic_daemon_transient_requeue(), _seed() (+6 more)

### Community 160 - "local.py"
Cohesion: 0.14
Nodes (12): I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage, utf8_byte_v1_tokens(), LessonCandidate, LocalSelectionResult, _prefilter_lessons(), _prefilter_skills(), _score_bm25(), select_local() (+4 more)

### Community 161 - "test_i3_1_review_regressions.py"
Cohesion: 0.09
Nodes (34): parse_operator_body(), _loop(), test_a_host_version_change_after_the_latest_doctor_run_shows_in_deep_health(), _deep(), test_a_layer2_config_change_after_the_latest_doctor_run_shows_in_deep_health(), _deep(), test_a_replayed_sp2_era_health_result_still_validates_its_stored_object(), _render() (+26 more)

### Community 162 - "AuthGate"
Cohesion: 0.03
Nodes (31): _dispatch(), run_fixture_rehearsal(), _write_bootstrap(), AuthGate, AtomicRequestAuthState, _MutableRequestAuthState, apply_credential_capability_bindings(), AuthSnapshot (+23 more)

### Community 163 - "Path"
Cohesion: 0.06
Nodes (21): InitRequest, test_f3_hard_kill_after_first_byte_never_leaves_partial_final_name_and_retry_completes(), artifact_rel(), assert_foreign_byte1_stage_preserved(), assert_foreign_marker_and_stages_refused(), assert_init_preserves_files(), assert_kill_retry_outcome(), assert_only_published_init_files() (+13 more)

### Community 165 - "test_i2_close_01_canonical_compat.py"
Cohesion: 0.14
Nodes (19): _assert_backup_rejected(), _assert_manifest_raw_u007f(), _Choice, _DictSub, _FloatSub, _ListSub, _pre_r41_json(), _rewrite_manifest_pre_r41() (+11 more)

### Community 166 - "_posix_dev_ino_sim"
Cohesion: 0.05
Nodes (39): _clone_stat_with_dev_ino(), _is_within_exact_components(), _posix_dev_ino_sim(), _alloc_fd(), close(), __init__(), _lex_norm(), _sim_close() (+31 more)

### Community 167 - "WorkspaceBinding"
Cohesion: 0.06
Nodes (24): Kiểm tra lại bản sửa, Kết luận đối chiếu, Quy trình release, Từng finding và cách xử lý, Đối chiếu review ngoài · SP1 đợt 2, Kết quả kiểm tra lại và provenance, Scope và gate, Xử lý từng nhận xét (+16 more)

### Community 168 - "Txn"
Cohesion: 0.08
Nodes (15): Task 10: GC của CAS, Task 9: CAS có holder, D1. Khởi động theo nhu cầu từ phiên owner, D2. Định danh daemon trước khi gửi bí mật, D3. Principal, quyền và bootstrap giữa hai đợt, D4. Side effect và replay, D5. Deadline, hàng đợi và recovery, D7. Phạm vi công bố tool và nghiệm thu (+7 more)

### Community 169 - "test_bounded_worker.py"
Cohesion: 0.10
Nodes (29): _assert_alive_then_end(), _bounded(), _bounded_failure(), open_session(), _open(), _pid_of(), spawn(), test_answer_before_reading_the_whole_request_fails_closed() (+21 more)

### Community 170 - "process_started_at_for_pid"
Cohesion: 0.05
Nodes (43): _mock_lookup(), test_t9_r07_slow_collector_off_deadline_and_concurrent_calls(), _call(), _mock_lookup(), test_utc_now_z_aligned_with_process_creation_clock_and_sub_millisecond_progression(), _holders_on_third(), test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline(), _gated_lookup() (+35 more)

### Community 171 - "bootstrap_templates.py"
Cohesion: 0.13
Nodes (18): _adopt_legacy(), BootstrapPlan, BootstrapTargetPlan, _capture_handler(), _check_chain_no_links(), _checkout_capture_paths(), codex_layer2_rules_text(), _expected_digest() (+10 more)

### Community 172 - "AssuranceLevel"
Cohesion: 0.04
Nodes (55): Class 5: Strict Test Typing, Verifier Contract & List Item Oracle (`tests/integration/test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`), _invalid(), _Reader, _sk_flags(), SshSigVerifier, _unauthenticated(), _invalid(), _unauthenticated() (+47 more)

### Community 173 - "collect"
Cohesion: 0.11
Nodes (5): collect(), EnvironmentProbe, OsEnvironmentProbe, PathFacts, RootFacts

### Community 174 - "test_outbox_r8_migration_and_limits.py"
Cohesion: 0.11
Nodes (19): stream_dir_key(), _enqueue_hook(), _mk_event(), _record_digest(), _same_bucket_key(), _stream_dir(), test_r8_finding1_legacy_v1_v2_cursor_survives_gap_event_ack_and_backfills_digest(), test_r8_finding2_interrupted_migration_and_frame_reconcile_preserve_binding_count_cap() (+11 more)

### Community 175 - "stdio.py"
Cohesion: 0.03
Nodes (89): M1 — JSON Schema vs Runtime `SkillPatchInput` Divergence, Task 1 · Schema canonical, codec và catalog, evaluate_shallow_health(), make_checked_error(), doctor_payload_scope(), _require_store_wide_doctor_job(), _await_owner_future(), _check_live_budget() (+81 more)

### Community 177 - "LockHandle"
Cohesion: 0.08
Nodes (8): LockFactory, LockHandle, LockProbePort, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _PortOnlyLockFactory, _PortOnlyLockHandle

### Community 178 - "Kế hoạch trích xuất Super-brain2"
Cohesion: 0.14
Nodes (13): 1. Nguồn và mục tiêu, 2. Vì sao không copy nguyên được (số đo trên `f83271d`), 3. Kiến trúc đích, 4. Hàng rào tự động (Giai đoạn 0, làm trước khi chuyển code), 5. Phạm vi và thứ tự chuyển, 6. Quy trình chuyển một module, 7. Quyết định cần chủ dự án chốt, 8. Rủi ro (+5 more)

### Community 179 - "test_r6_doctor_snapshot_is_not_starved_by_periodic_maintenance"
Cohesion: 0.14
Nodes (10): _aged_orphan(), _Maintenance, _expire(), _gc(), _note(), _SnapshotHold, _gated(), _spy_steps_while() (+2 more)

### Community 180 - ".value"
Cohesion: 0.08
Nodes (9): integrity_level(), integrity_level_name(), is_app_container(), _open_token(), _entropy(), _sensitive_key(), _is_structural_id(), _Run (+1 more)

### Community 181 - "IdGenerator"
Cohesion: 0.36
Nodes (7): id_timestamp_ms(), IdGenerator, test_clock_rollback_keeps_ids_increasing(), test_counter_overflow_borrows_a_millisecond(), test_id_timestamp_ms_reads_the_embedded_timestamp(), test_ids_are_v7_and_strictly_increasing_across_4096_in_one_ms(), test_ids_from_threads_are_unique()

### Community 182 - "ToolCommand"
Cohesion: 0.04
Nodes (25): ToolCommand, test_loopback_client_connect_sets_tcp_nodelay_before_connect(), test_socket_configuration_failure_releases_slot_before_tls_and_next_connection_succeeds(), call_loop(), _DaemonTestDomain, _episode_args(), _job_succeeded(), _pred() (+17 more)

### Community 183 - "IntentKind"
Cohesion: 0.18
Nodes (23): validate_policy_intent_payload(), is_uuid(), build_policy_snapshot(), decode_stored_principal(), ensure_v2_tables(), _parse_policy_version(), policy_allows(), read_policy_request_digest_key() (+15 more)

### Community 184 - ".at"
Cohesion: 0.09
Nodes (43): _spy_read_snapshot(), assert_refused_without_replacement(), lose_brain_db(), store_db_files(), test_crash_after_the_store_publish_still_opens_and_then_marks_the_store_published(), test_crash_during_the_initial_create_still_opens(), test_fresh_root_still_creates_the_store(), test_lost_main_db_after_an_acked_hold_blocks_startup() (+35 more)

### Community 185 - "test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks"
Cohesion: 0.08
Nodes (5): test_raising_future_callbacks_log_static_code_without_leaking_exception_text_or_traceback(), test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks(), _hold_owner_c(), _on_ready_c(), _run_serve_c()

### Community 186 - "Path"
Cohesion: 0.16
Nodes (4): _BasePublisher, _onedrive_reasons(), _rename_noreplace(), DurabilityReport

### Community 187 - "test_imports.py"
Cohesion: 0.16
Nodes (19): Task 1: Scaffold dự án và hàng rào kiến trúc, _edges(), files_over(), find_fault_hooks(), find_package_cycles(), visit(), find_violations(), _imports() (+11 more)

### Community 188 - "test_cli_init_and_authority.py"
Cohesion: 0.23
Nodes (13): assert_rest_owner_only(), check_refused(), loosen(), make_backup(), make_directory_link(), target_file(), test_a_backup_directory_that_is_a_link_is_refused(), test_a_backup_file_that_is_a_symlink_is_refused() (+5 more)

### Community 189 - "_ControllableOffsetClock"
Cohesion: 0.10
Nodes (6): _assert_backward_jump_defers_schedule(), _ControllableOffsetClock, _OwnerWaitSpy, _pause_near_due_and_wait(), _RecordedWait, _ScheduleAndCommitSpies

### Community 190 - "test_remediation_c04_r2_cas_siblings.py"
Cohesion: 0.18
Nodes (15): complete_backups(), fresh_root(), held_blob_moved_behind_a_linked_shard(), hex_of(), make_directory_link(), outside_blob_behind_a_linked_shard(), outside_directory(), test_copy_blobs_refuses_a_blob_that_is_a_symlink() (+7 more)

### Community 191 - "test_tls_expiring_health_zero_request_io_while_periodic_doctor_due"
Cohesion: 0.14
Nodes (22): 2. Sibling Sweep, test_tls_expiring_health_uses_clock_and_no_io(), _bg_frame(), _capture_sql_trace(), _trace(), _in_bg(), _shallow(), _spy_read_tls() (+14 more)

### Community 192 - "init_entry.py"
Cohesion: 0.11
Nodes (25): _complete_init_under_runtime(), drop_stages(), persist(), sweep_prefix(), track_stage(), _enroll_or_verify_signer(), _enrollment(), InitReport (+17 more)

### Community 193 - "_NonOwnerParentPermissions"
Cohesion: 0.10
Nodes (11): _collect_problems(), inspect_entry(), PermissionProblem, _make_dir_link(), _NonOwnerParentPermissions, test_r03_staging_rejects_dotdot_journal_id_preexisting_file_and_allows_non0700_parent(), stat_physical_identity(), test_r03_win_stat_physical_reads_link_attrs_from_opened_handle() (+3 more)

### Community 194 - "ProducerCaptureGap"
Cohesion: 0.04
Nodes (32): CaptureIngestService, drain_outbox(), _merge_acks(), partition_pending_for_batch(), should_evict_outbox_entry(), CapturePrivacyGate, _contains_substring(), CaptureBatchAck (+24 more)

### Community 195 - "PolicySessionMixin"
Cohesion: 0.14
Nodes (3): SessionBindingRecord, _decode_binding(), PolicySessionMixin

### Community 196 - "toml_tables.py"
Cohesion: 0.16
Nodes (12): _extract_trailing_trivia(), _insert_trivia(), _locate_leaf_slot(), merge_toml_table(), _parse_toml(), _plain_dict(), remove_toml_table(), _validate_path() (+4 more)

### Community 197 - "test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths"
Cohesion: 0.09
Nodes (8): _init_restore_env(), _make_dir_link(), _post_tls(), _ssh_sig_b64(), _ssh_signer(), test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths(), __init__(), __init__()

### Community 198 - "5. Phân loại lỗi, redaction và quy tắc stop/cleanup"
Cohesion: 0.50
Nodes (4): 5. Phân loại lỗi, redaction và quy tắc stop/cleanup, Kiểm soát rò rỉ dữ liệu trong evidence, Mã trạng thái và stage lỗi chuẩn, Quy trình dừng và cleanup sau mỗi lần thử

### Community 200 - "MonkeyPatch"
Cohesion: 0.15
Nodes (15): _fsync_directory(), full_fsync(), directory_fd_from_a_file(), fail_full_fsync(), full_fsync(), FakeFcntl, file_fd(), spy_fsync() (+7 more)

### Community 201 - "_hook_adapter_bridge.py"
Cohesion: 0.16
Nodes (12): AdapterCaptureStatus, strip_forbidden_client_keys(), adapt_native_hook_payload(), _compute_dedup_key(), _extract_native_payload(), _extract_raw_session_id(), prepare_native_hook(), _build() (+4 more)

### Community 202 - "json_hook_groups.py"
Cohesion: 0.17
Nodes (13): _argv_runs_hook(), _current_part(), _event_list(), extract_hook_groups(), _is_legacy_object(), is_managed_group(), is_managed_handler(), _managed_only() (+5 more)

### Community 203 - "test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations"
Cohesion: 0.09
Nodes (5): test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations(), _crash_end(), _pause_once(), _run_with_exec_reject_lstat(), _lstat_exec_reject_eio()

### Community 204 - "ci_steps"
Cohesion: 0.14
Nodes (8): ci_jobs(), ci_matrix_list(), ci_steps(), test_ci_runs_the_locked_gate_with_evidence_and_uploads_it_always(), test_ci_three_jobs_workflow_contract(), test_ci_checkout_steps_require_full_history_fetch_depth_zero(), test_ci_initial_and_gate_checkouts_use_reviewed_bytes_with_hostile_git_defaults(), test_ci_checks_externally_anchored_seal_before_and_after_acceptance()

### Community 205 - "ToolCommand"
Cohesion: 0.03
Nodes (50): B · T7a stdio độc lập, T7b nối daemon, parse_capture_batch_ack(), CaptureClient, LoopbackClient, LoopbackTarget, LoopbackTransportError, _prepare_capture_request(), _prepare_post_payload() (+42 more)

### Community 206 - "prepare_review_job"
Cohesion: 0.08
Nodes (64): 10. Stage-2 Round-4 Codex Finding Remediation Notes (3-Part Fix Notes for `#41`), 11. Stage-2 Round-5 Codex Finding Remediation Notes (3-Part Fix Notes for `#52`), 13. Stage-2 Round-7 Codex Finding Remediation Notes (3-Part Fix Notes for `#77`), 14. Stage-2 Round-8 Codex Finding Remediation Notes (3-Part Fix Notes for `#83`), 15. Stage-2 Round-9 Codex Finding Remediation Notes (3-Part Fix Notes for `#89`), 3. Per-Item Exclusion Matrix (`build_exclusion_matrix_dataset`), 4. Pre-Send / Retry Recheck & Fallback Matrix (`test_runner_drift_before_send_does_not_spawn` & F1/F2 Tests), 7. Round-1 Finding Remediation Notes (3-Part Fix Notes for `#14`) (+56 more)

### Community 207 - "FailingParentSync"
Cohesion: 0.13
Nodes (13): _release(), FailingParentSync, test_a_real_io_error_from_the_directory_sync_primitive_fails_the_put_and_is_retried(), test_an_unsupported_directory_sync_degrades_without_failing_the_put(), test_retry_after_a_failed_cas_sync_syncs_cas_again_before_returning(), test_retry_through_store_content_syncs_cas_before_the_ref_is_written(), observed(), checked() (+5 more)

### Community 208 - "SkillGetResultView"
Cohesion: 0.16
Nodes (4): _apply(), _apply(), SkillGetResultView, apply()

### Community 209 - "WindowsPublisher"
Cohesion: 0.17
Nodes (10): _move_file_ex(), WindowsPublisher, _winerror(), FlakyMoveFileEx, test_persistent_sharing_violation_is_filesystem_busy(), test_transient_sharing_violation_is_retried(), test_windows_disk_full_maps_to_storage_full(), test_windows_flags_use_write_through() (+2 more)

### Community 210 - ".on_stage_policy"
Cohesion: 0.12
Nodes (12): Finding `#2` [Critical] — Monotonic Policy Accounting, `(job_id, attempt)` Scope/Epoch Validation & Collision-Safe Policy Restore, Stage-2 `#3` [Important] — Scope-Isolated Policy Restore, Live-Cost Precedence & Snapshot-Only Divergence Lock, 3.1 `brain.db` `v14` (`STORE_V14_MIGRATION`) & Restore, 3.2 `policy.db` `v11` (`POLICY_V11_MIGRATION`) & Restore, 3. Exact SP3 / SP4 Interfaces & Schema Surface, SessionPolicyRestoreStageHook, _lock_scope_in_db(), _lock_staged_scopes() (+4 more)

### Community 211 - "inc3_i34_crash_child.py"
Cohesion: 0.38
Nodes (7): _adapters_for(), main(), _mark(), _run_serve_recover(), _on_ready(), _run_serve_recover_stop(), _on_ready()

### Community 212 - "test_pre_job_fault_kills_and_reaps_suspended_process"
Cohesion: 0.05
Nodes (16): _make_win32_proxy_kernel32(), _hook_close(), __init__(), _track_non_job_open(), test_pre_job_fault_kills_and_reaps_suspended_process(), _hook_assign(), _hook_close(), _hook_create() (+8 more)

### Community 213 - "test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches"
Cohesion: 0.07
Nodes (18): _clean_env(), FakeRunner, run_with(), test_failed_preflight_is_not_accepted(), test_failed_uv_sync_is_not_accepted_and_worktree_is_removed(), test_failed_worktree_removal_is_reported_and_not_accepted(), test_junit_temp_file_is_removed(), test_phase_failure_is_not_accepted_and_worktree_is_removed() (+10 more)

### Community 214 - "test_native_hook_config_schema.py"
Cohesion: 0.31
Nodes (16): _checkout(), _expected_argv(), _legacy_applied_claude(), _legacy_object(), _preview(), test_a_checkout_bootstrapped_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_codex_checkout_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_drifted_legacy_claude_bootstrap_is_a_conflict() (+8 more)

### Community 215 - "_handler"
Cohesion: 0.17
Nodes (15): _r9_abort_tcp(), _r9_read_http_request(), _r9_write_http_json(), _handler(), _make_handler(), _handler(), test_r9_post_sendall_abort_never_retries_after_post_sent(), _handler() (+7 more)

### Community 216 - "digest_bytes"
Cohesion: 0.02
Nodes (126): 3. Đề xuất quyết định §19 (trạng thái: `proposed`), S2-10 M1 (`#162` Minor: Preserving `profile_binding_mismatch` and Normalized `recipient_env_mismatch` Across Spawn-Pin Verification), S2-1 F3 (`_custom_spawn_fn` Non-`win32` Guard, Honest `spawned` State, & Zero-Exit Output Gate), S2-2 F5 (`GuardedReviewRunner` Pre-Existing Stale / Symlinked `review_output.json`), S2-5 F1 (`#91` Critical: Binding Executable, Config Files, & Authorized Env to Recipient Profile), S2-5 F3 (`#91` Important: Non-Deletable Pin `FILE_SHARE_PIN_DIR`, Stdin Pin Reuse, Concurrency Lock, & Verified Output Consumption), S2-5 F8 (`#91` Important: Platform-Guard Audit of Windows-Only Tests in `test_sp4_review_host_profile.py`), S2-6 F3-a (`#115` Important: Per-Result Identity Binding & Sequential Reuse Invalidation in `GuardedReviewRunner`) (+118 more)

### Community 217 - "2026-10-30-super-brain2-system-design.md"
Cohesion: 0.25
Nodes (4): Lượt 1, Lượt 2 và kết luận, Review trước triển khai · SP1 đợt 2, Đối chiếu phạm vi

### Community 218 - "Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)"
Cohesion: 0.33
Nodes (5): Câu hỏi cần chủ dự án quyết định, Ghi chú quy trình, Kết luận, Phát hiện, Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)

### Community 219 - "core/errors.py"
Cohesion: 0.02
Nodes (90): _json_loads_mapping(), __getattr__(), Layer2ReceiptVerdict, OperatorHandle, outcome_to_json(), register_maintenance_backend(), _allocate_distinct_ack_id(), _live_layer2_degraded() (+82 more)

### Community 220 - "inc2_t8_child.py"
Cohesion: 0.11
Nodes (12): serve_config_path(), _cli_main(), main(), _mark(), _process_start(), _serve(), _on_ready(), fixture_hooks() (+4 more)

### Community 221 - "assert_promotion_state_unchanged"
Cohesion: 0.06
Nodes (53): 5. Atomic Whole-Batch Refusal Matrix, Stage-1 F1 (Lens 2 + Lens 10: Preserve commit-time `revision_epoch` on surviving items), Stage-1 F2 (Lens 10 + Lens 11: Unshadowed refusal guards & exact `(code, reason)` oracle assertions), Stage-1 F3 (Lens 6: Full-identifier approval & live precondition recheck for `apply_default_switch`), Stage-1 F4 (Lens 6 + §8.7: Signed approval & live recheck for `approve_variant_merge`), Stage-1 Fix Notes (Round-1 `@reviewer` F1–F4, M1–M4), Stage-1 M1 (Lens 10: Backend-driven `capture_state`), Stage-1 M3 (Lens 4: Quarantine across all read paths) (+45 more)

### Community 222 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 223 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 224 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 225 - "ExposureEvidence"
Cohesion: 0.15
Nodes (12): 2.1 Danh tính phiên gắn kép hai kho (`session_ref`), 2.2 Hồ sơ người nhận theo đoạn phiên (`SessionSegment`), 2.3 Phân loại `ExposureEvidence` trên từng `Event` / item (§7.2, §8.10), 2. Hồ sơ người nhận theo `SessionSegment` & Bằng chứng tiếp xúc `ExposureEvidence` (§7.2, §8.10), Round-10 M3 (`Minor` — Lens 11: Clarify §2:34 Outbound `mx.completed is True` vs Manual Fallback `local_capture` Rules), Round-4 M5 (`Minor` — Lens 6 & 11: Authoritative SQLite Provenance Rehydration Scope Boundary), classify_exposure_evidence(), _invalid() (+4 more)

### Community 226 - "test_stage2_round6_event_refs_digest_tokens_strenum_and_clone"
Cohesion: 0.05
Nodes (20): 5. Verification & Mutation Receipts (After Final Edit), Round-7 F4 (`Important` — Lens 7 & 8: Strict `ReviewSendBranch` Identity & `exp_meta` from `rechecked`), SelectedReviewItem, test_stage2_live_sibling_tokens_quota_fallback_policy_and_digest_atomicity(), get_repo_policy(), has_read_acl(), __init__(), test_stage2_round6_event_refs_digest_tokens_strenum_and_clone() (+12 more)

### Community 227 - "with"
Cohesion: 0.27
Nodes (17): steps, steps, steps, steps, steps, continue-on-error, if, name (+9 more)

### Community 228 - "Endpoint"
Cohesion: 0.07
Nodes (9): Identity, Endpoint, _arbiter_test_config(), test_loopback_server_reuses_prevalidated_ssl_context(), test_parse_identity_response_codec_contract(), _dummy_profile(), test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards(), object_problems() (+1 more)

### Community 229 - "NativeHostReceipt"
Cohesion: 0.07
Nodes (29): 1.1 Phiên bản & bằng chứng quan sát được (read-only), 1.2 Ma trận trường quan sát O2/O9 theo từng loại dữ liệu (`unknown` / `unavailable` fail-closed), 1. Bảng nền host đã xác minh & Ma trận Capture O2/O9 (`Claude Code` & `Codex`), 3.1 Danh mục nhóm lệnh Authority bắt buộc cấu hình `ask` ở Lớp 2 (§11.3 & I3 plan), 3.2 Neo `NativeHostReceipt` & Quy tắc vô hiệu hóa kép, 3. Lớp 2 (§11.3), 11 nhóm lệnh Authority & Vô hiệu hóa `NativeHostReceipt`, 4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4), 4.2 Tách mốc rời `active` và mốc tạo checkpoint `in_progress_unknown` (`SP2-3`/`SP2-4`, §7.3–§7.4) (+21 more)

### Community 230 - "test_codex_remediation_c3_i5_i11"
Cohesion: 0.18
Nodes (13): I11 — `prepare_task` Delivery Exceeding `context_budget_tokens` via Over-Budget Continuity L0, compute_skill_closure_digest(), _call_ok(), _dispatch(), _k(), test_codex_remediation_c3_i5_i11(), test_get_artifact_skill_delivery_item_b_explicit_mode_pin_change_and_quarantine(), test_prepare_task_search_knowledge_zero_cas_reads_scope_pins_and_dr_lock() (+5 more)

### Community 231 - "_loopback_wire.py"
Cohesion: 0.09
Nodes (29): Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện, SP2-1 · Hợp đồng `mcp-tools-v2`, handshake `schema_digest` và kênh wire nội bộ, _check_wire_schema_digest(), decode_call(), decode_capture_batch(), decode_identity_response(), decode_result(), encode_call() (+21 more)

### Community 232 - "_drive"
Cohesion: 0.20
Nodes (6): _belongs(), _Clock, _drive(), _Scenario, test_c07_overlapping_requests_never_emit_an_ok_sample_with_another_requests_spans(), test_c07_positive_control_sequential_requests_give_ok_samples_with_own_spans()

### Community 234 - "Trace"
Cohesion: 0.15
Nodes (8): error_code(), main(), pin(), Trace, exchange(), hooks(), reserved(), response()

### Community 235 - "test_remediation_c01_r4_reading_leftovers.py"
Cohesion: 0.26
Nodes (10): a_link_named_like_a_leftover_is_not_followed(), assert_normal_data_intact(), database(), kill_a_reader(), leftovers(), make_directory_link(), seeded_root(), test_a_junction_named_like_a_reader_leftover_is_not_followed() (+2 more)

### Community 236 - "Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native"
Cohesion: 0.22
Nodes (9): 1. Phạm vi SP1 đợt 2 và phần chuyển giao, 2. Cơ chế pin source, khác biệt spec và provenance artifact, 3. Baseline Task 8 và ma trận Gate / OS của Task 9, 4. Verdict Q4 · Kết nối native theo từng host, 5. Đối chiếu §20, bảng crash và giới hạn phải giữ khi đóng, Baseline lịch sử tại pin Task 8 (`3527a99803059cb06b5120cd18edea2e1a828857`), Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native, Không thuộc SP1 đợt 2 (hoãn đúng theo D1–D8 và spec §20) (+1 more)

### Community 237 - "test_physical_fs_and_no_replace.py"
Cohesion: 0.14
Nodes (9): _CrossVolumePhysicalFs, _make_dir_link(), test_physical_identity_does_not_follow_links_and_rejects_surrogate_ancestor(), test_physical_identity_missing_file_dir_and_same_path_replacement(), test_posix_append_never_drops_a_record_when_its_lock_stays_contended(), test_posix_publish_no_replace_hardlink_fallback_preserves_late_target(), test_publish_no_replace_preserves_physical_id_and_refuses_late_target(), test_select_apply_staging_dir_same_and_cross_volume_keeps_git_clean() (+1 more)

### Community 238 - "test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning"
Cohesion: 0.02
Nodes (53): _ensure_trusted_dir(), _nearest_existing(), OsPhysicalFs, _reject_path_spelling(), _require_anchor_volume_id(), select_apply_staging_dir(), verify_physical_target(), _check_child_identity() (+45 more)

### Community 239 - "_grant_wide_access"
Cohesion: 0.15
Nodes (13): _grant_wide_access(), test_r7_control_vanished_and_recreated_widened_is_repaired_and_reported(), test_r7_fresh_report_match_survives_vanish_and_recreate(), test_r7_tighten_walk_file_vanished_and_recreated_clean_at_inspect(), test_r7_tighten_walk_file_vanished_and_recreated_clean_at_repair(), _act(), test_r8_f2_adjacent_type_flip_in_verify_and_secure_fails_closed(), _flip_action() (+5 more)

### Community 240 - "gate-windows-worker"
Cohesion: 0.17
Nodes (15): strategy, strategy, strategy, strategy, if, name, runs-on, strategy (+7 more)

### Community 241 - "ast"
Cohesion: 0.20
Nodes (9): _ctx_names(), _name(), test_w02_checker_accepts_the_owner_shape(), test_w02_checker_refuses_breaches(), test_w02_only_the_owner_path_sets_canonical_payload_from_verified_bytes(), _tree(), violations(), test_codex_bootstrap_proposes_checkout_scoped_authority_prompt_rules() (+1 more)

### Community 242 - "test_t8_closure_privacy_r5_shapes.py"
Cohesion: 0.38
Nodes (10): _filtered(), _kv_with(), _patch(), test_r5_added_fixed_shape_is_applied_to_every_match(), test_r5_added_key_value_alternative_shape_is_applied(), test_r5_positive_control_unpatched_text_without_a_match_is_kept(), test_r5_wider_shipped_auth_header_rule_redacts_new_matches(), test_r5_wider_shipped_auth_scheme_rule_redacts_new_matches() (+2 more)

### Community 243 - "test_i4_r9_doctor_payload_fault_classification.py"
Cohesion: 0.07
Nodes (34): _runner(), test_a1_3_lease_rollback_leaves_no_ghost_state_and_recovers(), test_a2_1_commit_snapshot_lost_ack_reconciles_run_and_clears_dirty(), test_a2_2_end_failed_and_abandon_launch_store_busy_never_poison_cache(), test_a2_3_attempt_3_retryable_end_failed_dead_letter_wakes_immediately(), _transient_snap(), test_a2_4_restore_clears_finished_cache_and_isolates_prior_epoch(), _direct_fence_and_rebind() (+26 more)

### Community 244 - "Counter"
Cohesion: 0.26
Nodes (6): append(), Counter, open_v1_and_append(), registry(), test_handler_downgrade_with_live_tables_is_refused_before_any_write(), test_the_matching_version_still_opens_writes_and_rebuilds()

### Community 245 - "test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator"
Cohesion: 0.12
Nodes (6): test_r22_03_select_staging_dir_zero_side_effects_on_wrong_volume(), _spy_mkdir(), test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator(), _spy_fstat(), _spy_win_id(), _trigger_swap()

### Community 246 - "execute_fix"
Cohesion: 0.15
Nodes (9): DoctorFixTicket, parse_fix_request_body(), execute_fix(), _authorize(), _live_rt(), _stop(), _store_action(), prepare_fix() (+1 more)

### Community 247 - "StoreKernelTx"
Cohesion: 0.09
Nodes (9): MirrorCandidate, WorkspaceMirrorReadPort, _decoded(), _lineage_ref(), _mirror_candidate(), _snapshot(), StoreKernelTx, after_start() (+1 more)

### Community 248 - "os/workspaces.py"
Cohesion: 0.12
Nodes (19): build_registration(), canonical_remote_locator(), _file_locator(), _fold(), _host_port(), _invalid(), _is_absolute(), _is_within_checkout() (+11 more)

### Community 249 - "SP4-0 · Hồ sơ host O9, NativeHostReceipt và Đề xuất Quyết định §19"
Cohesion: 0.14
Nodes (11): 1. Baseline đã ghim và môi trường đo, 2. Ma trận hồ sơ host O9 và NativeHostReceipt *(bản chụp lịch sử 2026-12-05 — xem receipt hiện hành tại [2026-12-06 §4](2026-12-06-sp4-0-o9-cleanup-hardening.md#4-per-profile-o9-verdicts-win32-observer-sp4-o9-local-observer-v1))*, 4. Phạm vi sẵn sàng, điểm chờ SP3 và thiếu hụt bằng chứng, 5. Locked Owner Decisions (`2026-12-07` — Superseded `proposed` §19 Status), Bằng chứng còn thiếu (Backlog sau SP4-0), SP4-0 · Hồ sơ host O9, NativeHostReceipt và Đề xuất Quyết định §19, Điểm chờ SP3 trước khi mở SP4-1, 1. Pinned Commits, Contract Digests & Schema Versions (+3 more)

### Community 250 - "SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive"
Cohesion: 0.25
Nodes (7): 2. R15-02 · P3 — Exact Runnable Commands, Honest Excerpt Labeling & Un-Elided Raw Archive (`mutants_r16.log`, `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md`), 3.1 `Mutant 1` (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`), 3.2 `Mutant R15-01` (`src/superbrain/storage/_skill_models.py:188` empty `harness_notes` `""` -> `None`), 3.3 Case A `Mutant 2a`, `2b1`, `2b2`, `2c` (`mutants_r16.log:145-911`) & Post-Revert Pytest GREEN (`mutants_r16.log:913-924`), 3. Isolated Mutation Receipts & Exact Runnable Commands (Full Un-Elided Logs in `mutants_r16.log`), 4. Final GREEN & Static Checks (strictly after final code/test edit & all restorations), SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive

### Community 251 - "ports/skills.py"
Cohesion: 0.04
Nodes (39): 3.9 Kiểm soát DTO có cấu trúc ở tầng `application/` (lót đường Dashboard chỉ-đọc), 3.3 Unified Admission & Wire Surface, M3 — `validate_skill_patch` no-op contentless patches & closure size check, 5. P3 (M1) — Base64 Trailing Newline Rejection in `schemas/mcp-tools-v2.json`, 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`), 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), SP3-1 · Khóa wire v2 và mô hình miền, _apply() (+31 more)

### Community 252 - "RealPytestRunner"
Cohesion: 0.26
Nodes (5): RealPytestRunner, reasons_naming(), run_gate_on(), test_a_run_with_a_non_strict_xpass_is_not_accepted(), test_passes_and_expected_failures_are_still_classified_as_such()

### Community 253 - "map_os_error"
Cohesion: 0.21
Nodes (6): _is_disk_full(), map_os_error(), OsLockFactory, _OsLockHandle, _Overlapped, _probe_held_os()

### Community 254 - "_AdmittedOwnerSession"
Cohesion: 0.04
Nodes (13): _AdmittedOwnerSession, _claim_and_submit_job(), dispatch_worker_command(), scan_continuity_if_due(), schedule_continuity_tasks(), step_owner_work(), WorkerCommand, WorkItem (+5 more)

### Community 255 - "run_sp2_doctor_probes"
Cohesion: 0.22
Nodes (7): _candidate_checkouts(), probe_sp2_layer2_readonly(), probe_sp2_store_readonly(), run_sp2_doctor_probes(), Sp2GapStatus, Sp2SessionStatus, _table_exists()

### Community 256 - "test_t8_review_p01_n03_edge_cost.py"
Cohesion: 0.20
Nodes (10): _child(), _policy(), _shape_ok(), check(), test_n03_deadline_is_honoured_promptly_during_the_edge_search(), test_n03_long_wrapper_run_token_is_decided_in_linear_time(), test_n03_short_token_under_a_long_head_stays(), test_n03_twenty_long_patterns_without_a_deadline_are_linear() (+2 more)

### Community 257 - "os_adapters"
Cohesion: 0.05
Nodes (81): Writer lock, Các điểm plan đã đúng, đối chiếu với code, Task 4: Quyền owner-only và đồng hồ, SystemClock, os_adapters(), acquire_writer(), LockState, os_() (+73 more)

### Community 258 - "test_t8_closure_privacy_r4_literals.py"
Cohesion: 0.35
Nodes (7): _filtered(), optional_literal_shape(), test_r4_added_key_value_alternative_ending_in_escape_then_literal_is_redacted(), test_r4_added_shape_with_optional_literal_redacts_both_spellings(), test_r4_escape_alternative_near_misses_are_kept(), test_r4_optional_literal_shape_near_misses_are_kept(), _with_alternative()

### Community 259 - "architecture/test_remediation_i2_os01.py"
Cohesion: 0.30
Nodes (10): make_package(), find_os_boundary_violations(), _is_forbidden_module(), _is_os_adapter_path(), OsBoundaryViolation, _scan_file(), test_no_os_branching_outside_os_adapters(), test_scanner_allows_os_adapters_and_non_platform_stdlib_uses() (+2 more)

### Community 260 - "_run_main"
Cohesion: 0.13
Nodes (13): _age_ns_darwin(), _age_ns_linux(), _age_ns_windows(), process_start_monotonic_ns(), _entry_start_ns(), _run_main(), _fake_exit(), _gaps() (+5 more)

### Community 261 - "test_swap.py"
Cohesion: 0.11
Nodes (30): live_state(), builder(), build(), fake_clock_os(), file_contents(), held(), make_stage(), raising() (+22 more)

### Community 262 - "ServedReceiptRecord"
Cohesion: 0.10
Nodes (20): Stage-2 Round-5 F2 (Lens 4, 6, 8, 10: Pre-existing unpinned Delivery stops serving `DORMANT` variants), Stage-2 Round-5 F4 (Lens 4, 6, 10: Enforce enrolled `SignerRecord.public_key` & `key_digest` in `_verify_signed_approval`), Stage-2 Round-5 F5 (Lens 6, 10: Derived rate properties on `DefaultSwitchProposal` + failure-only drift coverage), Stage-2 Round-5 F7 (Lens 10: Non-coincident `promotion_queue` ranking & deterministic tie-break oracle + mutant), Stage-2 Round-5 Fix Notes (`@codex-reviewer` `#51` F1–F7, M1–M2 & `@reviewer` `#47` failure-only drift), Stage-2 Round-5 M1 (Lens 3, 4, 10: Reserved collision keys tested across batch, merge, and default switch builders), Stage-2 Round-5 M2 (Lens 10, 11 / §20 case 15: Traceable commands, `superbrain.__file__`, & artifact digests in §7), Stage-2 Round-6 F1 (Lens 4, 6, 10: `create_delivery` enforces `prepare_task` nomination; Delivery retry tracks live eligibility) (+12 more)

### Community 263 - "Super-brain2 Parallel Development Implementation Plan"
Cohesion: 0.15
Nodes (13): A · Tiếp tục và đóng Task 6b, C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim, D · T9 chuẩn bị fixture, native sau gate T8, Global Constraints, Ngân sách full gate, Phân công có thể bắt đầu song song, Phần có thể làm song song sau SP1 đợt 2, Quy tắc tích hợp (+5 more)

### Community 264 - "2026-11-26-sp3-skill-loop.md"
Cohesion: 0.15
Nodes (8): 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1, 3. Yêu cầu dành cho Reviewer độc lập, SP3-0 Pre-Review Note (11-Lens Check), Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03), R4-01 · P1 · Cổng đối soát DR duy nhất `reconcile_skill_blocks` kiểm kê 100% ref snapshot, R4-03 · P2 · Bổ sung `"skill_revocation_history_unknown"` vào hợp đồng wire & fixture SP3-1, Fix Note · Re-review SP3-0 Vòng 6 (R6-01), R6-01 · P2 · Fixture tích hợp phải tách request, response hợp wire và metadata oracle cùng tiền điều kiện tạo được kết quả dương

### Community 265 - "steps"
Cohesion: 0.26
Nodes (12): EVENT_BASE, EVENT_NAME, steps, steps, env, id, if, name (+4 more)

### Community 266 - "adapt_harness_event"
Cohesion: 0.12
Nodes (14): 11-Lens Self-Audit, ClaudeCodeCaptureAdapter, CodexCaptureAdapter, adapt_harness_event(), AdaptedCaptureEvent, HarnessCaptureContext, HarnessConfigInspection, read_scoped_transcript_file() (+6 more)

### Community 267 - "os"
Cohesion: 0.01
Nodes (115): _trace_abort_all(), _trace_finish(), _trace_join(), _trace_holders(), _trace_lookup(), _trace_started(), digest(), main() (+107 more)

### Community 268 - "raw_i33_store"
Cohesion: 0.34
Nodes (14): I33Seed, _post_after_move_before_phase(), _post_after_policy_grant_ended(), _post_after_policy_turn_intent(), _post_after_publish_before_phase(), _post_before_move_original(), _post_before_publish_replacement(), _post_rollback_after_move_replacement() (+6 more)

### Community 269 - "test_a_retry_in_a_new_process_syncs_cas_before_the_ref"
Cohesion: 0.28
Nodes (7): FailingParentSync, held(), store(), test_a_retry_in_a_new_process_syncs_cas_before_the_ref(), observed(), test_a_retry_whose_cas_resync_fails_again_fails_and_records_no_ref(), test_the_put_after_a_failed_resync_syncs_cas_again()

### Community 270 - "PolicyStore"
Cohesion: 0.03
Nodes (91): 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Task 13: Backup và verifier tự rút thông tin từ DB, _fallback_from_policy(), _run(), PolicyStore, test_r02_case102_settle_usage_not_found_and_conflict_never_clear_policy_outcome_unknown_hold(), _call_ok(), test_continuity_worker_3phase_quarantine_redaction_and_restore_epoch() (+83 more)

### Community 271 - "gate-macos-aggregate"
Cohesion: 0.18
Nodes (10): env, T9_TEST_SEAL_R19_SHA256, if, name, needs, runs-on, timeout-minutes, jobs (+2 more)

### Community 272 - "sqlite_error"
Cohesion: 0.02
Nodes (75): 11-Lens Table (Whole SP2-4 Change), Defect Classes Caught & Fixed During Integration and Audit, Evidence Receipts (Outside Repo Tree), Finding C — Fail-Closed Store v8 Upgrade Guard (`apply_handoff_store_v8`), Request for Independent Reviewer, SP2-4 Pre-Review Note (11-Lens Self-Audit), 1. Invariant, Finding 1 (P2) — `events_since_agent` Must Track Cumulative Committed Events Since the Last Agent Write (+67 more)

### Community 273 - "BrainError"
Cohesion: 0.02
Nodes (113): 1. P1 (I8) — Explicit Handoff `artifact_kind` Preservation Across Normalization, Pre-Queue Admission, and Legacy HMAC Verification, Manifest trích xuất, _get_locked(), _decode_summary_and_sources(), _parse_resume_ref(), _parse_seen_refs(), _verify_legacy_read_ack_hmac(), extract_projected_read_acks() (+105 more)

### Community 274 - "_tls_identity.py"
Cohesion: 0.29
Nodes (6): ExpectedDaemonIdentity, _load_server_cert(), _mismatch(), resolve_expected_identity(), _same_endpoint(), verify_profile_tls_identity()

### Community 275 - "test_win32_failed_child_setup_releases_owned_resources"
Cohesion: 0.21
Nodes (6): popen(), test_win32_failed_child_setup_releases_owned_resources(), capture_child(), remember_job(), test_win32_second_pump_start_failure_rolls_back_child(), capture_child()

### Community 276 - "Phát hiện"
Cohesion: 0.20
Nodes (10): Báo cáo review độc lập SP3-0, F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7, F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống, F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất, F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Phát hiện (+2 more)

### Community 277 - "Phát hiện cần xử lý"
Cohesion: 0.20
Nodes (10): Báo cáo re-review độc lập SP3-0 · Vòng 2, Kết quả đối chiếu F1–F6, Phát hiện cần xử lý, Phạm vi, R2-01 · P1 · Restore cả hai kho thiếu quy tắc thu hồi skill không hết hạn, R2-02 · P2 · Quy tắc từ chối epoch cũ loại cả revision còn trong snapshot, R2-03 · P2 · Fixture O5 buộc đề cử lesson chưa active, R2-04 · P1 · Đường khôi phục activation bỏ ngỏ kiểm quyền hiện hành (+2 more)

### Community 278 - "kernel_schema.py"
Cohesion: 0.05
Nodes (31): 2. Sibling Sweep, apply_capture_store_v6(), apply_continuity_store_v7(), _create_continuity_tables(), _create_link_table(), _create_sweep_table(), _definitions(), _drop_legacy_copies() (+23 more)

### Community 279 - "worker"
Cohesion: 0.33
Nodes (9): worker(), close(), commit(), connect(), execute(), rollback(), span(), wrap() (+1 more)

### Community 280 - "test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order"
Cohesion: 0.24
Nodes (10): _Case, test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order(), _at(), _before_endpoint_publish(), _finish(), _on_ready(), _owner_stop(), _quiesce() (+2 more)

### Community 281 - "review_web_entry.py"
Cohesion: 0.03
Nodes (33): ReviewSession, _is_abs(), main(), open_review_web_server(), _parse_args(), _ParsedReviewWebCli, run_review_web_cli(), strict_b64url_decode() (+25 more)

### Community 282 - "run_observed_owner"
Cohesion: 0.08
Nodes (17): test_t9_r01_verifier_single_read_and_run_observed_owner_config_digest(), readlink(), holder(), _child_bootstrap(), _find_pid_by_socket_inode(), _linux_boot_parameters(), _linux_socket_holder(), _lookup_process_clock() (+9 more)

### Community 283 - "3. Verbatim Isolated Mutation Diffs & Receipts"
Cohesion: 0.20
Nodes (9): 2. R14-02 · P3 — Exact Reproducible Case A Mutation Diffs & Assertion Traces (`docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md`, `tests/storage/test_sp3_skill_restore.py`), 3.1 Mutant 1 (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`), 3.2 Mutant 2a (`R14-02` — Case A insertion check `:2232` & `:2235`), 3.3 Mutant 2b1 (`R14-02` — Case A baseline `:2232` only; `:2235` & `:2239` pass, `:2241` fails), 3.4 Mutant 2b2 (`R14-02` — Case A rename `:2232` & `:2239`; `:2235` passes, `:2239` fails), 3.5 Mutant 2c (`R14-02` — Case A post-reopen `:2265`), 3. Verbatim Isolated Mutation Diffs & Receipts, 4. Final GREEN & Static Checks (after final edit & all restorations) (+1 more)

### Community 284 - "ShutdownReport"
Cohesion: 0.18
Nodes (7): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal-P2 (P2): Oracle Cutoff Chung Cho Shutdown Daemon (`test_kernel_daemon.py:5223`), expire(), teardown_on_owner(), ShutdownReport

### Community 285 - "WindowsPublisher"
Cohesion: 0.15
Nodes (21): Task 5: `durable_publish` và mức độ bền, _components(), DarwinPublisher, _detect_darwin(), detect_fs(), _detect_linux(), _detect_windows(), _existing_ancestor() (+13 more)

### Community 286 - "portability"
Cohesion: 0.22
Nodes (8): jobs, portability, name, permissions, contents, if, needs, runs-on

### Community 287 - "host_version.py"
Cohesion: 0.23
Nodes (5): _parse_version_line(), probe_installed_host_version(), probe_observed_host_versions(), probe_windows_codex_appx_version(), run_host_version_command()

### Community 288 - "continuity_refresh_handler"
Cohesion: 0.17
Nodes (4): continuity_refresh_handler(), ContinuityExecutorPort, _RuntimeLike, WorkerJobContext

### Community 289 - "admit_existing_pair"
Cohesion: 0.02
Nodes (99): Bảng đo T01–T25 + file đã sửa (`diag-remediate-v11/py3.14` & `py3.11`, tổng thời gian `testcase` theo file), Task 2 · Schema, principal và policy authority, Task 6 · Daemon và loopback admission, reset_signers(), ResetReport, kernel_store_extensions(), migrate_offline(), OfflineMigrationReport (+91 more)

### Community 290 - "main.py"
Cohesion: 0.33
Nodes (10): _is_valid_abs_path(), _is_valid_wait_ms(), main(), _parse_bootstrap_args(), _parse_cli_args(), _parse_doctor_args(), _parse_restore_args(), _parse_review_args() (+2 more)

### Community 291 - "Stage-2 Round-3 Fix Notes (`@codex-reviewer` `#26`: F1–F9, M1–M3)"
Cohesion: 0.10
Nodes (14): Stage-2 Round-3 F2 (Lens 4, 6: Clear stale `project_heads` upon promotion & check `rec.scope is SkillScope.PROJECT`), Stage-2 Round-3 F3 (Lens 4, 6, 8: `propose_variant_merge` caller authority & source eligibility before diff/storage), Stage-2 Round-3 F4 (Lens 4, 7, 10: Quarantine must beat `no_longer_eligible` on Delivery retry), Stage-2 Round-3 F6 (Lens 6, 10: Independent uniqueness of `served_receipt_id`, `read_ack_id`, & non-empty `task_id`), Stage-2 Round-3 F7 (Lens 4, 6, 7: Default-switch blocks `executable`/`command_reference` metadata), Stage-2 Round-3 F9 (Lens 6, 10: Unshadowed `principal_id` & `repo_id` checks in Delivery test), Stage-2 Round-3 Fix Notes (`@codex-reviewer` `#26`: F1–F9, M1–M3), Stage-2 Round-3 M1 (Lens 11: `c6` `RiskLevel.LOW` & `envelope.subject_revision` alignment) (+6 more)

### Community 292 - "Phát hiện"
Cohesion: 0.25
Nodes (8): Báo cáo re-review độc lập SP3-0 vòng 3, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 2, R3-01 · P1 · Restore khi mất policy sống chưa bảo toàn thu hồi skill, R3-02 · P1 · Restore kho chính có thể tái áp activation từ grant của đời kho cũ, R3-03 · P2 · Ca full ref đang ghim đúng bản head nên bỏ lọt lỗi, R3-04 · P2 · Contract ReadAck skill chưa chốt digest bắt buộc

### Community 293 - "test_stop_before_ready_does_not_depend_on_background_event_conversion"
Cohesion: 0.22
Nodes (5): fail_second_start(), test_stop_before_ready_does_not_depend_on_background_event_conversion(), before_publish(), fire(), start()

### Community 294 - "GIT_CONFIG_COUNT"
Cohesion: 0.54
Nodes (8): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, env, env, env, env, env

### Community 295 - "_init"
Cohesion: 0.26
Nodes (9): _init(), _signer_reset_rows(), _ssh_enrollment(), test_brain_init_refuses_an_existing_store_without_touching_bytes(), test_brain_init_routes_to_the_isolated_init_entry(), test_cli_subprocess_on_posix_keeps_execv_replacement_semantics(), test_main_with_explicit_argv_never_replaces_the_calling_process(), test_reset_signers_offline_replaces_signers_and_fences_old_approvals() (+1 more)

### Community 297 - "ServedReceiptRecord"
Cohesion: 0.20
Nodes (11): Stage-2 Round-7 F1 (Lens 2, 4, 6, 10: Preserve `issued_scope`/`issued_status` on `ServedReceiptRecord` & deduplicate `read_ack_id` globally), Stage-2 Round-7 F2 (Lens 4, 5, 10: Emit `ServedReceiptRecord` on every `ok` `get_artifact`, refresh dormancy at active `OWNER` delivery issuance, & isolate explicit receipts), Stage-2 Round-7 F6 (Lens 10, 11: Self-contained RED, artifact SHA-256 digests, & complete portable mutation runner in §7), Stage-2 Round-7 Fix Notes (`@codex-reviewer` `#82`: F1–F6, M1–M2), Stage-2 Round-7 M1 (Lens 10: Unshadowed `has_read_ack` guard & live pre-supersession `PROJECT` head ack in queue test), Stage-2 Round-7 M2 (Lens 6, 8, 10: Multi-skill Delivery `(A, B)` single-ref retrieval, reversed order, omitted ref, & unnominated ref `C` per `§20 case 99`), Stage-2 Round-8 F3 (Lens 4, 7, 8: Fail closed in `restore_dormant_variant` on revoked, quarantined, or restricted-lineage skills & sweep byte/lifecycle entry points), Stage-2 Round-8 F5 (Lens 10, 11: Strict `rc == 1` + per-mutant `EXPECTED_FAILURES` checks, Mutant #58 alignment, & reproducible Round-6 `git show` command) (+3 more)

### Community 298 - "compute_checkout_config_digest"
Cohesion: 0.27
Nodes (6): _codex_rule_file_digests(), compute_checkout_config_digest(), _has_unsafe_segment(), _is_link_or_reparse(), read_safe_text_file(), verify_checkout_containment()

### Community 299 - ".path"
Cohesion: 0.15
Nodes (10): test_r7_report_probe_survives_vanish_and_recreate(), test_r7_tighten_walk_dir_vanished_and_recreated_clean_at_scandir(), _vanish_recreate_dir(), _do(), _do(), _win_not_found(), _not_found_then_deny_lookup(), _do() (+2 more)

### Community 300 - "test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access"
Cohesion: 0.24
Nodes (3): _read_from_wheel(), test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access(), __enter__()

### Community 301 - "test_t8_closure_normalize.py"
Cohesion: 0.44
Nodes (8): _at(), _containers(), _episode(), _mutate(), test_c04_mutating_any_nested_input_container_leaves_result_unchanged(), test_c04_mutating_any_nested_result_container_leaves_input_unchanged(), test_c04_no_result_container_is_an_input_container(), test_c04_positive_control_result_equals_input_content()

### Community 302 - "test_t8_closure_privacy_r3_casefold.py"
Cohesion: 0.29
Nodes (5): added_shape(), _filtered(), test_r3_added_case_insensitive_fixed_shape_is_redacted_on_both_branches(), test_r3_added_case_insensitive_shape_near_misses_are_kept(), test_r3_existing_case_insensitive_key_value_rule_matches_folded_spelling()

### Community 303 - "inc3_crash_child.py"
Cohesion: 0.29
Nodes (11): _adapters_for(), main(), _mark(), _process_start(), _rows(), _run_journal_op(), _run_serve_recover(), _on_ready() (+3 more)

### Community 304 - "windows"
Cohesion: 0.29
Nodes (7): run, windows, shell, defaults, if, runs-on, timeout-minutes

### Community 305 - "_skill_delivery_store.py"
Cohesion: 0.07
Nodes (14): 7. Important #5 (I10) — Lossless Partial `skill_patch` via `sections_json`, Class 1: SP3 Port/Store Structural Protocol Conformance (`src/`), has_unresolved_pin_loss_sql(), list_active_candidates_sql(), list_pins_for_repo_sql(), read_skill_delivery_item_sql(), read_skill_get_result_sql(), record_skill_delivery_tx() (+6 more)

### Community 307 - "_plant_squatter_hook"
Cohesion: 0.39
Nodes (8): _plant_squatter_hook(), _plant_once(), racing_mkdir(), racing_os_mkdir(), racing_rename(), racing_rename_dir(), racing_replace(), _same()

### Community 308 - "test_any_exception_from_the_real_probe_is_a_reason"
Cohesion: 0.29
Nodes (5): assert_refused_naming(), run_gate_green(), test_any_exception_from_collect_environment_is_a_reason(), broken(), test_any_exception_from_the_real_probe_is_a_reason()

### Community 309 - "_patch_doctor_enqueue_busy"
Cohesion: 0.24
Nodes (4): _EnqueueTx, _patch_doctor_enqueue_busy(), _on_queued(), _transact()

### Community 310 - "retry-safe-sqlite-migration-check"
Cohesion: 0.33
Nodes (5): Pitfalls, Procedure, retry-safe-sqlite-migration-check, Verification, When to use

### Community 311 - "_live_internal_tokens"
Cohesion: 0.33
Nodes (8): Round-4 F2 (`Important` — Lens 8: Per-`LineageRef` `owner_id`/`repo_id` & Item Binding Tokens), Round-6 F2 (`Important` — Lens 4 & 8: Ban `profile_config_digest`, `RecipientProfile` Digests, & `item_id` in `_live_internal_tokens`), Stage-2 F3 (`Important` — Lens 8: Internal & Sibling Token Coverage), _content_carries_internal_ref(), _item_internal_tokens(), _live_internal_tokens(), fingerprint_tokens(), profile_digests()

### Community 312 - "_BlockingPermissions"
Cohesion: 0.22
Nodes (5): _BlockingPermissions, _is_under(), _faulty_snapshot(), _barrier(), _tag_split_pair()

### Community 313 - "gate-windows-aggregate"
Cohesion: 0.33
Nodes (6): if, name, needs, runs-on, timeout-minutes, gate-windows-aggregate

### Community 314 - "matrix"
Cohesion: 0.40
Nodes (6): os, python, strategy, fail-fast, matrix, strategy

### Community 315 - "with"
Cohesion: 0.33
Nodes (6): with, fetch-depth, if-no-files-found, name, path, version

### Community 316 - "_raise_not_found_variant"
Cohesion: 0.29
Nodes (5): _raise_not_found_variant(), _RawPosixEnoentOSError, _RawWinNotFoundOSError, _act(), _act3()

### Community 317 - "_kernel_approval.py"
Cohesion: 0.03
Nodes (63): _check_premeta_policy(), _count(), canonical_utc(), effective_risk(), RecoveryGrant, SignerEnrollment, ApplyTurnIntent, active_signers() (+55 more)

### Community 318 - "StoreProposalAdapter"
Cohesion: 0.06
Nodes (25): Stage-1 M2 (Lens 10: Q25 positive twin), _check_q25(), assert_not_skill_or_internal_target(), _collapse_path_tokens(), _contains_segment_subsequence(), _invalid(), ManagedSliceManifest, normalize_proposal_rel_path() (+17 more)

### Community 319 - "Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7"
Cohesion: 0.40
Nodes (4): Finding mới, Kết luận, Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7, Đối chiếu nhanh N1–N7

### Community 320 - "Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3"
Cohesion: 0.40
Nodes (4): Finding, Ghi chú, Kết luận, Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3

### Community 321 - "Review vòng 5 (đóng) · Plan SP1 đợt 2"
Cohesion: 0.40
Nodes (4): Finding còn lại, Kết luận, Review vòng 5 (đóng) · Plan SP1 đợt 2, Tổng kết các vòng

### Community 323 - "test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification"
Cohesion: 0.14
Nodes (4): test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification(), _is_endpoint_target(), publish(), write_new()

### Community 324 - "gate"
Cohesion: 0.40
Nodes (5): if, name, runs-on, timeout-minutes, gate

### Community 325 - "gate-macos-worker"
Cohesion: 0.40
Nodes (5): if, name, runs-on, timeout-minutes, gate-macos-worker

### Community 326 - "on"
Cohesion: 0.40
Nodes (5): on, pull_request, push, branches, branches

### Community 327 - "env"
Cohesion: 0.40
Nodes (5): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, SEAL, env

### Community 328 - "scope"
Cohesion: 0.40
Nodes (5): scope, portable, if, outputs, runs-on

### Community 329 - "on"
Cohesion: 0.40
Nodes (5): on, pull_request, push, branches, branches

### Community 330 - "child"
Cohesion: 0.20
Nodes (4): child(), filtered(), observe(), _positive()

### Community 331 - "test_windows_m1_workflow_fallback_selector_behavior"
Cohesion: 0.22
Nodes (4): test_ci_seal_helper_rejects_changed_input_and_changed_manifest(), test_windows_m1_workflow_fallback_selector_behavior(), _git(), _run_case()

### Community 333 - "test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe"
Cohesion: 0.15
Nodes (7): test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe(), _arm_cancel_on_delivery(), _pause_once_for_cancel(), _wrapped_done(), _wrapped_set_exception(), _wrapped_set_result(), _hold_owner_gate()

### Community 334 - "test_gate_serial_phase.py"
Cohesion: 0.08
Nodes (36): budget_reason(), Call, _dispatch_raw_io_audit(), _extract_usefixtures_names(), FakeClock, _junit_for_shard(), _pytest_calls(), _pytest_phase() (+28 more)

### Community 335 - "evaluate_takeover_edit_gate"
Cohesion: 0.32
Nodes (5): evaluate_takeover_edit_gate(), HandoffTakeoverEditDecision, test_takeover_edit_gate_scopes_not_stored_policy_to_open_handoff_takeover(), gate(), gate()

### Community 336 - "test_faults.py"
Cohesion: 0.20
Nodes (11): read_pause_marker(), run_python(), test_crashpoint_is_inert_for_other_names(), test_crashpoint_reports_hit_and_exits_86(), test_disabled_crashpoint_neither_pauses_nor_crashes(), test_disabling_other_crashpoints_changes_nothing(), test_every_crashpoint_is_also_a_pausepoint(), test_pausepoint_blocks_until_a_line_arrives_on_stdin() (+3 more)

### Community 337 - "_tighten_case"
Cohesion: 0.22
Nodes (4): _Gate, _install_block(), _run_blocked_fix(), _tighten_case()

### Community 338 - "JobService"
Cohesion: 0.04
Nodes (29): _cutoff_from_payload(), PreparedContinuityCommit, _task_id_from_payload(), _conflict(), _invalid(), JobService, complete(), reserve_invocation() (+21 more)

### Community 340 - "Kết quả O11a qua OpenRouter"
Cohesion: 0.29
Nodes (6): Kết quả chấm cuối O11a/b, Kết quả O11a qua OpenRouter, Kết quả O11a sau nhắc và thay môi trường O11b, Lượt làm rõ M3 và chẩn đoán Codex, O11a/b · Receipt review ngày 05/12/2026, Đính chính cấu hình Claude Code

### Community 341 - "shim_entry.py"
Cohesion: 0.40
Nodes (3): main(), _parse_shim_profile_arg(), _write_stderr()

### Community 342 - "main"
Cohesion: 0.33
Nodes (7): _is_abs_path(), main(), _OfflineRestoreArgs, _parse_owner_args(), _parse_restore_owner_args(), _run_serve(), _write_stderr()

### Community 343 - "LedgerEntry"
Cohesion: 0.04
Nodes (44): PolicyView, _StaticRoPolicyView, _apply_provider_settled(), _corrupt(), _int(), JobsProjection, _meta(), _one_row() (+36 more)

### Community 348 - "_run_migrate_child"
Cohesion: 0.22
Nodes (8): _child_main(), _current_win32_creation_ticks(), _emit(), _run_migrate_child(), _after_policy_step(), _run_serve_child(), _on_ready(), _watch_stdin_for_cmd()

### Community 350 - "WorkspaceBinding"
Cohesion: 0.07
Nodes (10): observe_within_budget(), BootstrapAuthorization, WorkspaceBinding, WorkspaceRegistration, SnapshotDescriptor, SnapshotObservation, test_snapshot_descriptor_one_of_and_dirty_digest_changes_digest(), test_snapshot_observation_available_iff_descriptor() (+2 more)

### Community 367 - "test_t8_closure_privacy_r5_paths.py"
Cohesion: 0.39
Nodes (4): _filtered(), test_r5_path_pattern_spelling_is_enforced(), test_r5_path_pattern_spelling_is_enforced_alongside_the_default_list(), test_r5_unenforceable_path_pattern_is_refused_at_policy_build()

### Community 368 - "Stage-2 Round-2 Fix Notes (`@codex-reviewer` `#16`: F1–F8, M1–M2)"
Cohesion: 0.17
Nodes (10): Stage-2 Round-2 F2 (Lens 2, 6, 10: Exact `head_ref` attribution for default-switch `ReadAck`s & rates), Stage-2 Round-2 F3 (Lens 4, 6: Merge target variant & skill ID uniqueness), Stage-2 Round-2 F4 (Lens 4, 7, 10: Quarantine on `SkillRef.digest` & component resources), Stage-2 Round-2 F5 (Lens 4, 6, 7: Live re-validation of merged output closure in `approve_variant_merge`), Stage-2 Round-2 F6 (Lens 4, 8: §8.7 project-content identifiers, arbitrary root paths, & L2 files), Stage-2 Round-2 Fix Notes (`@codex-reviewer` `#16`: F1–F8, M1–M2), Stage-2 Round-2 M1 (Lens 10: Exact returned bytes check on positive `get_artifact`), Stage-2 Round-2 M2 (Lens 11 / `AGENTS.md`: Complete 3-part fix notes for every finding) (+2 more)

### Community 370 - "Bàn giao SP1 đợt 1: nền tảng storage"
Cohesion: 0.29
Nodes (7): Bàn giao SP1 đợt 1: nền tảng storage, Bảng crash và các tình huống storage, Bằng chứng và tiếp tục, C01–C08 sau remediation, Các giới hạn phải giữ khi đóng, Môi trường và receipt, Phạm vi

### Community 371 - "Báo cáo re-review độc lập SP3-0 vòng 5"
Cohesion: 0.29
Nodes (7): Báo cáo re-review độc lập SP3-0 vòng 5, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 4, R5-01 · P1 · Mở khóa đã duyệt có thể áp sang snapshot chưa đối soát, R5-02 · P2 · Recovery activation còn trỏ tới tên khóa DR đã thay thế, R5-03 · P2 · Fixture DR chưa kiểm việc giữ handoff và chiếu lại replay

### Community 372 - "KernelIdempotencyStore"
Cohesion: 0.05
Nodes (14): SystemMonotonicClock, _CallableMonotonicClock, _verify_domain_pair(), StagedBlob, _default_is_expired(), KernelBlobStager, KernelIdempotencyStore, _after() (+6 more)

### Community 373 - "Fix Note · Review độc lập SP3-0 (F1–F6)"
Cohesion: 0.29
Nodes (7): F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống (§8.8), F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt `manual_submission` (§8.11), F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Fix Note · Review độc lập SP3-0 (F1–F6), Kiểm tra phần mới sửa & trạng thái đồng bộ SP2-5

### Community 377 - "Báo cáo re-review độc lập SP3-0 vòng 7"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 7, Giới hạn, Phát hiện, Phạm vi và xác minh, R7-01 · P2 · Fixture gán đổi epoch cho thao tác restore riêng policy, R7-02 · P2 · Oracle không đọc CAS mâu thuẫn với việc dựng handoff L0

### Community 379 - "SP3-6 Codex Round 21 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts"
Cohesion: 0.33
Nodes (5): 2. R21-02 · P3 — Separate Helper-Side vs Caller-Side Assertions, Commit-Range Diffs, and Archived Logs (`docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`, `r14..r17-fix-note.md`), 3.1 Clean Commit 1 Gate Archived in `pre_mutant_r22.log` (`86d90192969d66a2c2fb6260c8729055e8e9cc2d`), 3.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r22.log`), 3. Verification Summary & Detached-Worktree Mutation Receipts, SP3-6 Codex Round 21 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

### Community 380 - "SP3-0 · Fix note sau review toàn bộ SP3"
Cohesion: 0.40
Nodes (4): F6 · Receipt khi đọc skill, Rà mã sản phẩm SP3-1, Rà độc lập gói A, SP3-0 · Fix note sau review toàn bộ SP3

### Community 383 - "Stage-2 Round-10 Fix Notes (`@codex-reviewer` `#126`: F1, F1-adj, F2-adj, F4, F5, M1–M2)"
Cohesion: 0.40
Nodes (5): Stage-2 Round-10 F1 (Lens 4, 6: Deduplicate authenticated `record_usage` calls across all channels `mcp_delivery`, `mcp_explicit`, `local_file`), Stage-2 Round-10 F5 (Lens 7, 10, 11: Enforce strict per-node JUnit XML failure parity with zero cross-node pooling), Stage-2 Round-10 Fix Notes (`@codex-reviewer` `#126`: F1, F1-adj, F2-adj, F4, F5, M1–M2), Stage-2 Round-10 M1 (Lens 10: Make `PROJECT` altered-retry test reach `event_id` dedup and add positive fresh-`event_id` control), Stage-2 Round-10 M2 (Lens 10, 11: Align mutation summary counts in §7 to current suite & remove stale `deselected` counts)

### Community 386 - "ErrorCode"
Cohesion: 0.04
Nodes (63): _missing_error(), _read_checked_file_bytes(), read_client_ca(), read_client_credential(), read_client_endpoint(), read_client_profile(), read_owner_json_object(), _require_config_abs_path() (+55 more)

### Community 390 - "Báo cáo re-review độc lập SP3-0 vòng 4"
Cohesion: 0.29
Nodes (7): Báo cáo re-review độc lập SP3-0 vòng 4, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 3, R4-01 · P1 · Mở khóa sau disaster recovery chưa có tiêu chí xác nhận lịch sử chặn, R4-02 · P2 · ReadAck cần chọn contract theo loại receipt lưu trên server, R4-03 · P2 · Mã degraded sau disaster recovery còn thiếu trong hợp đồng wire

### Community 400 - "check_project_content"
Cohesion: 0.12
Nodes (27): Stage-2 Round-10 F4 (Lens 4, 7, 8: LIFO balanced-stack inline wrapper scanner for nested bold & triple underscore `___`), Stage-2 Round-11 Imp #2 (Lens 4, 10: Paragraph/block-bounded inline delimiter scanning in `_iter_inline_blocks`), Stage-2 Round-12 Imp #1 (Lens 4, 7, 10: Block-accurate Markdown splitting for same-depth blockquotes, Setext headings, & indented list items), Stage-2 Round-14 Finding #1 (Lens 4, 7, 10: Recursive wrapper peeling inside HTML comments & parsed attribute values with void-tag unquoted-slash safety), Stage-2 Round-15 Imp #4 (Lens 4, 10: Gate-first ordering in clean-block test, isolated `numeric_and_backtick` cases, & direct `recorded_usage_event_keys` snapshot diff check), Stage-2 Round-20 Finding #3 (Lens 10: Stabilize `nested_list_depth_continuation_scaling` against `(0.54s, 0.70s)` runtime flake), Stage-2 Round-21 Finding #3 (Lens 11: Reconcile Round-20 Finding #3 ratio test names & synchronize §1/§6/§7/§8), Stage-2 Round-3 F5 (Lens 4, 8, 10: §8.7 single-component POSIX paths & resource filenames) (+19 more)

### Community 424 - "Báo cáo re-review độc lập SP3-0 vòng 6"
Cohesion: 0.40
Nodes (5): Báo cáo re-review độc lập SP3-0 vòng 6, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 5, R6-01 · P2 · Fixture replay DR chưa khớp request và response MCP

### Community 427 - "Báo cáo re-review độc lập SP3-0 vòng 8"
Cohesion: 0.50
Nodes (4): Báo cáo re-review độc lập SP3-0 vòng 8, Kiểm tra đã chạy, Kết quả, Phạm vi

### Community 429 - "_inject_close_fail_2"
Cohesion: 0.50
Nodes (3): _inject_close_fail_1(), _boom(), _inject_close_fail_2()

### Community 434 - "test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff"
Cohesion: 0.18
Nodes (3): test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff(), _build_k32(), _k32_hook()

### Community 460 - "ProjectionHandler"
Cohesion: 0.09
Nodes (14): check_history(), apply_to_handlers(), live_prefix(), ProjectionHandler, rebuild_prefix(), kernel_proposal_extensions(), _create_live_tables(), _create_tables() (+6 more)

## Knowledge Gaps
- **1 isolated node(s):** `super-brain2`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 6786 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **106 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `BrainError` connect `BrainError` to `_outbox_io.py`, `mcp_call_frame`, `GuardedReviewRunner`, `CaptureEventRecord`, `errno`, `reopen_kernel_job_runtime`, `test_capture_legacy_gap_replay.py`, `test_kernel_daemon.py`, `_fault_tx_record_gate`, `test_i4_r7_remediation.py`, `ApplyJournal`, `tighten_data_root_permissions`, `SkillReviewStorePort`, `test_i4_r4_remediation.py`, `OsAdapters`, `KindRegistry`, `_log_rotate.py`, `SkillService`, `_scratch_pin.py`, `1. Summary & Changes Implemented`, `_server_http.py`, `ResourceDigest`, `approvals.py`, `os_adapters`, `_post_operator`, `prepare_init_recovery`, `CallResult`, `sp4_promotion_fixtures.py`, `CallContext`, `create_store_backup`, `SkillStore`, `inc2_native.py`, `KernelRecord`, `Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)`, `Path`, `OutboxPermissionsPort`, `test_doctor_fix.py`, `test_signer_and_layer2_authority.py`, `JobRecord`, `test_i4_vanished_entry_walk.py`, `KernelBridge`, `KernelTx`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `test_kernel_native_receipt_contract.py`, `open_runtime`, `_privacy_rules.py`, `DaemonDoctorRunner`, `test_paths.py`, `test_capture_envelope_and_privacy.py`, `test_t8_review_p01_r3_spellings.py`, `OutboxSpool`, `review_profile.py`, `PrivacyFilter`, `test_ledger.py`, `test_t9_r02_socket_observation_lifetime_and_post_close_lookup_rejection`, `crash_cases.py`, `OwnerLoop`, `test_cas.py`, `FakeClock`, `merger.py`, `SkillRevisionView`, `db_of`, `test_kernel_receipts.py`, `canonical_json`, `test_durable.py`, `stat`, `kernel_job_service`, `reopen_kernel_job_runtime`, `test_i4_r7_leased_payload_settlement.py`, `SignerRecord`, `LineageRef`, `DeferredCallbackFuture`, `permissions.py`, `test_remediation_i2_t3_lineage.py`, `test_cas_gc.py`, `schema.py`, `test_i2_close_01_wire_replay.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `_wire_handoff.py`, `test_loopback_frames.py`, `_kernel_jobs.py`, `JsonValue`, `_win_atomic_append_no_follow`, `restore_store`, `SkillRef`, `test_remediation_c01_r4_reading_leftovers.py`, `test_kernel_privacy.py`, `ArtifactSendAttempt`, `reopen_kernel_job_runtime`, `LoopbackServer`, `PolicyAccountingMixin`, `test_remediation_c08_r6_root_itself.py`, `FixturePromotionStore`, `UsageRecord`, `ContentStore`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `test_i4_a1_a2_job_lifecycle.py`, `utc_timestamp`, `storage/test_remediation_i2_os01.py`, `ApprovalMessage`, `verify_backup`, `worker_rules.py`, `Path`, `test_t8_review_w01_private_equivalence.py`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `test_remediation_i2_t4a.py`, `_skill_ops.py`, `submit_episode`, `_safe_hooks`, `_policy_skills.py`, `SkillReviewService`, `review_input.py`, `test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper`, `AsyncThunkNotifier`, `test_i4_r8_doctor_integrity_settle.py`, `test_i4_r8_blob_verify_transient.py`, `test_i3_1_review_regressions.py`, `AuthGate`, `Path`, `Txn`, `bootstrap_templates.py`, `AssuranceLevel`, `collect`, `test_outbox_r8_migration_and_limits.py`, `stdio.py`, `ToolCommand`, `IntentKind`, `.at`, `Path`, `test_cli_init_and_authority.py`, `test_remediation_c04_r2_cas_siblings.py`, `init_entry.py`, `_NonOwnerParentPermissions`, `ProducerCaptureGap`, `PolicySessionMixin`, `toml_tables.py`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `_hook_adapter_bridge.py`, `test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations`, `ToolCommand`, `FailingParentSync`, `WindowsPublisher`, `.on_stage_policy`, `inc3_i34_crash_child.py`, `test_native_hook_config_schema.py`, `digest_bytes`, `core/errors.py`, `inc2_t8_child.py`, `assert_promotion_state_unchanged`, `ExposureEvidence`, `Endpoint`, `NativeHostReceipt`, `test_codex_remediation_c3_i5_i11`, `_loopback_wire.py`, `test_remediation_c01_r4_reading_leftovers.py`, `test_physical_fs_and_no_replace.py`, `test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning`, `_grant_wide_access`, `test_i4_r9_doctor_payload_fault_classification.py`, `Counter`, `execute_fix`, `StoreKernelTx`, `os/workspaces.py`, `ports/skills.py`, `map_os_error`, `_AdmittedOwnerSession`, `run_sp2_doctor_probes`, `test_t8_review_p01_n03_edge_cost.py`, `os_adapters`, `test_swap.py`, `ServedReceiptRecord`, `adapt_harness_event`, `os`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `PolicyStore`, `sqlite_error`, `_tls_identity.py`, `kernel_schema.py`, `review_web_entry.py`, `ShutdownReport`, `WindowsPublisher`, `admit_existing_pair`, `compute_checkout_config_digest`, `inc3_crash_child.py`, `_patch_doctor_enqueue_busy`, `_BlockingPermissions`, `_kernel_approval.py`, `StoreProposalAdapter`, `JobService`, `shim_entry.py`, `main`, `LedgerEntry`, `LeasedAttempts`, `_run_migrate_child`, `WorkspaceBinding`, `test_t8_closure_privacy_r5_paths.py`, `KernelIdempotencyStore`, `ErrorCode`, `_digest_field`, `win_pinned_security_descriptor`, `_require_strict_positive_int`, `ProjectionHandler`?**
  _High betweenness centrality (0.222) - this node is a cross-community bridge._
- **Are the 1002 inferred relationships involving `BrainError` (e.g. with `Đã hoàn thiện trong kernel SP1 đợt 2` and `1. Summary & Changes Implemented`) actually correct?**
  _`BrainError` has 1002 INFERRED edges - model-reasoned connections that need verification._
- **What connects `super-brain2` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `_outbox_io.py` be split into smaller, more focused modules?**
  _Cohesion score 0.03329065300896287 - nodes in this community are weakly interconnected._
- **Why does `ErrorCode` connect `ErrorCode` to `_outbox_io.py`, `mcp_call_frame`, `GuardedReviewRunner`, `CaptureEventRecord`, `errno`, `reopen_kernel_job_runtime`, `test_capture_legacy_gap_replay.py`, `test_kernel_daemon.py`, `_fault_tx_record_gate`, `test_i4_r7_remediation.py`, `ApplyJournal`, `tighten_data_root_permissions`, `test_i4_r4_remediation.py`, `OsAdapters`, `KindRegistry`, `_log_rotate.py`, `_scratch_pin.py`, `1. Summary & Changes Implemented`, `_server_http.py`, `ResourceDigest`, `approvals.py`, `os_adapters`, `_post_operator`, `prepare_init_recovery`, `CallResult`, `CallContext`, `create_store_backup`, `TransportTemplate`, `Path`, `OutboxPermissionsPort`, `test_doctor_fix.py`, `test_signer_and_layer2_authority.py`, `JobRecord`, `test_i4_vanished_entry_walk.py`, `KernelBridge`, `KernelTx`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `open_runtime`, `_privacy_rules.py`, `DaemonDoctorRunner`, `test_paths.py`, `test_capture_envelope_and_privacy.py`, `test_t8_review_p01_r3_spellings.py`, `OutboxSpool`, `review_profile.py`, `PrivacyFilter`, `test_ledger.py`, `test_t9_r02_socket_observation_lifetime_and_post_close_lookup_rejection`, `crash_cases.py`, `OwnerLoop`, `test_cas.py`, `FakeClock`, `merger.py`, `SkillRevisionView`, `db_of`, `test_kernel_receipts.py`, `canonical_json`, `test_durable.py`, `stat`, `kernel_job_service`, `reopen_kernel_job_runtime`, `test_i4_r7_leased_payload_settlement.py`, `SignerRecord`, `LineageRef`, `DeferredCallbackFuture`, `permissions.py`, `test_remediation_i2_t3_lineage.py`, `test_cas_gc.py`, `schema.py`, `test_i2_close_01_wire_replay.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `_wire_handoff.py`, `test_loopback_frames.py`, `_kernel_jobs.py`, `JsonValue`, `_win_atomic_append_no_follow`, `restore_store`, `SkillRef`, `test_remediation_c01_r4_reading_leftovers.py`, `test_kernel_privacy.py`, `ArtifactSendAttempt`, `reopen_kernel_job_runtime`, `LoopbackServer`, `PolicyAccountingMixin`, `_ArbiterTestSession`, `test_remediation_c08_r6_root_itself.py`, `test_i4_r6_job_payload_holder.py`, `UsageRecord`, `ContentStore`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `test_i4_a1_a2_job_lifecycle.py`, `utc_timestamp`, `storage/test_remediation_i2_os01.py`, `TransportHarness`, `ApprovalMessage`, `verify_backup`, `worker_rules.py`, `Path`, `test_t8_review_w01_private_equivalence.py`, `test_remediation_i2_t4a.py`, `_skill_ops.py`, `submit_episode`, `_policy_skills.py`, `SkillReviewService`, `test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper`, `AsyncThunkNotifier`, `test_i4_r8_doctor_integrity_settle.py`, `test_i4_r8_blob_verify_transient.py`, `test_i3_1_review_regressions.py`, `AuthGate`, `Path`, `Txn`, `process_started_at_for_pid`, `bootstrap_templates.py`, `AssuranceLevel`, `test_outbox_r8_migration_and_limits.py`, `stdio.py`, `ToolCommand`, `IntentKind`, `.at`, `test_cli_init_and_authority.py`, `test_remediation_c04_r2_cas_siblings.py`, `init_entry.py`, `_NonOwnerParentPermissions`, `ProducerCaptureGap`, `PolicySessionMixin`, `toml_tables.py`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `_hook_adapter_bridge.py`, `ToolCommand`, `FailingParentSync`, `WindowsPublisher`, `.on_stage_policy`, `inc3_i34_crash_child.py`, `test_native_hook_config_schema.py`, `digest_bytes`, `core/errors.py`, `inc2_t8_child.py`, `assert_promotion_state_unchanged`, `ExposureEvidence`, `Endpoint`, `NativeHostReceipt`, `_loopback_wire.py`, `test_physical_fs_and_no_replace.py`, `test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning`, `_grant_wide_access`, `test_i4_r9_doctor_payload_fault_classification.py`, `Counter`, `execute_fix`, `os/workspaces.py`, `ports/skills.py`, `map_os_error`, `_AdmittedOwnerSession`, `test_t8_review_p01_n03_edge_cost.py`, `os_adapters`, `test_swap.py`, `os`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `PolicyStore`, `sqlite_error`, `BrainError`, `_tls_identity.py`, `kernel_schema.py`, `review_web_entry.py`, `ShutdownReport`, `WindowsPublisher`, `admit_existing_pair`, `main.py`, `test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access`, `inc3_crash_child.py`, `_patch_doctor_enqueue_busy`, `_kernel_approval.py`, `StoreProposalAdapter`, `JobService`, `shim_entry.py`, `main`, `LedgerEntry`, `LeasedAttempts`, `WorkspaceBinding`, `test_t8_closure_privacy_r5_paths.py`, `KernelIdempotencyStore`, `win_pinned_security_descriptor`, `ProjectionHandler`?**
  _High betweenness centrality (0.092) - this node is a cross-community bridge._
- **Are the 1258 inferred relationships involving `ErrorCode` (e.g. with `5. Atomic Whole-Batch Refusal Matrix` and `Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`)`) actually correct?**
  _`ErrorCode` has 1258 INFERRED edges - model-reasoned connections that need verification._
- **Should `mcp_call_frame` be split into smaller, more focused modules?**
  _Cohesion score 0.04279279279279279 - nodes in this community are weakly interconnected._