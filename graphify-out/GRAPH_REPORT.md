# Graph Report - execute_sprint_3_plan  (2026-12-06)

## Corpus Check
- 703 files · ~1,245,975 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .lock 1)

## Summary
- 18745 nodes · 79001 edges · 433 communities (337 shown, 96 thin omitted)
- Extraction: 78% EXTRACTED · 22% INFERRED · 0% AMBIGUOUS · INFERRED: 17514 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `5383667a`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Scope
- _outbox_seq.py
- rendering.py
- time
- FakeClock
- fake_link
- KindRegistry
- test_kernel_daemon.py
- prepare_data_root
- test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning
- ApplyJournal
- permissions.py
- ApprovalMessage
- os_adapters
- test_i4_r4_remediation.py
- SessionStore
- KindRegistry
- Path
- KernelIdempotencyStore
- restore_store
- ArtifactReadAck
- staged
- test_windows_r18_f4_executor_post_harden_and_post_move_rechecks
- ResourceDigest
- ApprovalChannel
- os_adapters
- test_i4_owner_thread_remediation.py
- _Env
- BrainError
- RiskResource
- parametrize
- .at
- ._enqueue_record
- PolicyApplyAuthority
- FakeClock
- test_r55_codex_r48_rollback_remediations
- JobService
- test_apply_backup_mode.py
- os
- _policy_approvals.py
- RiskLevel
- test_signer_and_layer2_authority.py
- test_doctor_fail_closed_security_anti_fallback_and_lock_probe_ordering
- run_gate
- Path
- FixtureKernelDomain
- KernelTx
- enqueue_job
- test_kernel_native_receipt_contract.py
- parse_json
- open_runtime
- privacy.py
- DaemonDoctorRunner
- doctor_entry.py
- CallResult
- test_gate_receipt.py
- test_t8_review_p01_r3_spellings.py
- ProducerCaptureGap
- test_kernel_lineage.py
- KernelRecord
- test_t9_gate_job_drain.py
- PrivacyFilter
- KernelBridge
- .test_shutdown_drains_with_one_grace_and_closes_transport
- test_i4_r3_remediation.py
- OwnerSession
- _observe_raw_file_io
- test_cas.py
- test_i4_vanished_entry_walk.py
- json_hook_groups.py
- KernelTx
- test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation
- test_kernel_receipts.py
- pytest
- test_durable.py
- JobRecord
- test_t8_review_w01_canonical_reuse.py
- test_sp2_5_production_wiring.py
- test_i4_r7_leased_payload_settlement.py
- _settle_scenario
- application/doctor.py
- TransportTemplate
- _owner_loop_queue.py
- permissions.py
- WriterLease
- test_t9_client_sighting.py
- get_shared_t7_transport_template
- schema.py
- test_i2_close_01_wire_replay.py
- test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises
- BoundedJsonWorker
- Runtime
- inc3_i34_crash_cases.py
- test_loopback_frames.py
- test_remediation_i2_t3_lineage.py
- reopen_kernel_job_runtime
- Path
- test_cas_gc.py
- _grant_wide_access
- test_capture_envelope_and_privacy.py
- Inc2ChildProcess
- test_remediation_c01_wal_admission.py
- harness/_common.py
- test_kernel_privacy.py
- test_t8_closure_privacy.py
- PolicyStore
- core/kernel.py
- OsLockFactory
- seed_repo_grant
- test_r24_01_backup_stat_brain_io_error_preserves_rolling_back_for_retry
- Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan
- LoopbackServer
- test_remediation_c08_gate_environment.py
- application/skills.py
- _policy_accounting.py
- _ArbiterTestSession
- test_remediation_c08_r6_root_itself.py
- Scope
- _drive
- _run_restore_store
- OwnerLoop
- test_t9_libproc_client_pid.py
- Path
- test_win32_job_object_lifecycle_and_non_win32_graceful_noop
- NativeHostReceipt
- Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native
- test_outbox_durability_and_limits.py
- PermissionGuard
- create_store_backup
- FakeRunner
- open_test_loopback_transport
- test_i4_r6_job_payload_holder.py
- test_windows_r20_f1_f2_authority_and_sync_durability
- ._check
- _plant_squatter_hook
- _ScandirStatEntryProxy
- test_remediation_c04_r2_cas_siblings.py
- _AdmittedOwnerSession
- test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy
- .reconcile_skill_blocks
- _doctor_storage_probes.py
- test_t8_review_w01_private_equivalence.py
- _daemon_health.py
- test_remediation_i2_t4a.py
- storage/skills.py
- test_t8_closure_privacy_r2_gates.py
- Super-brain2: thiết kế hệ thống tổng thể
- test_t9_checkout_spelling.py
- test_outbox_r8_migration_and_limits.py
- PolicySkillMixin
- InstalledMcpPipeSession
- CaptureDoctorProbePort
- test_remediation_c04_cas_shard_boundary.py
- test_remediation_c08_r2_real_probe.py
- _policy_mutations.py
- SignerRecord
- crash_cases.py
- test_i4_r8_doctor_integrity_settle.py
- owner_entry.py
- make_operator_executor
- init_entry.py
- AuthGate
- _doctor_fix.py
- bootstrap_templates.py
- _posix_dev_ino_sim
- WorkspaceBinding
- TransportHarness
- fixture_daemon
- _log_rotate.py
- test_bounded_worker.py
- InstalledMcpPipeSession
- test_doctor_fix.py
- LoopbackTarget
- run_online_doctor_fix
- test_owner_driver_non_release_error_quiesced_and_timeout_logging
- test_doctor_snapshot_groups_and_durability_tier
- Kế hoạch trích xuất Super-brain2
- test_i4_a1_a2_job_lifecycle.py
- _Run
- IdGenerator
- review_web_entry.py
- test_i2_close_01_transport_stdio.py
- inc3_crash_cases.py
- Path
- Path
- test_imports.py
- test_finish_honors_cutoff_under_observed_join_leeway
- _ControllableOffsetClock
- test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences
- collect
- OwnerReply
- _NonOwnerParentPermissions
- _verified_store
- Path
- test_i2_close_01_canonical_compat.py
- test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths
- measure
- early_policy_backup
- doctor_probes_sp2.py
- _skill_delivery_store.py
- 2026-11-26-sp3-skill-loop.md
- test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations
- test_t9_ci_checkout_bytes.py
- test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order
- _doctor_reader.py
- test_t8_closure_privacy_r2_gates.py
- SkillCandidateRow
- test_kinds.py
- test_cli_review_continue_and_operator_proposal_continue
- test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks
- _hook_adapter_bridge.py
- assert_not_stored_policy_not_holder_ack_pair
- test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification
- .rebuild_projections
- _Glob
- .get_proposal
- AsyncThunkNotifier
- Scope
- doctor_probes_sp2_store.py
- Path
- The lenses
- The lenses
- The lenses
- test_stop_before_ready_does_not_depend_on_background_event_conversion
- test_metadata_writes_on_a_full_disk_are_storage_full
- with
- test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards
- run_fixture_rehearsal
- storage/workspaces.py
- test_t8_closure_wire.py
- _drive
- test_win32_failed_child_setup_releases_owned_resources
- Trace
- RecipientProfile
- _continuity_schema.py
- PhysicalObjectId
- test_i4_r7_remediation.py
- gate-windows-worker
- SkillRestoreStageHook
- test_t8_closure_privacy_r5_shapes.py
- test_r32_01_parent_acl_check_handle_pinned_blocks_aba_and_initial_absent_and_unpinned
- PolicySessionMixin
- Connection
- init_store
- durable.py
- os/workspaces.py
- _run_main
- PermissionProblem
- _init_doctor_root
- RealPytestRunner
- test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator
- core/errors.py
- PolicyView
- FailingParentSync
- _patch_fake_linux_holders
- test_t8_closure_privacy_r4_literals.py
- is_seq_acked_in_pages
- ast
- host_version.py
- WindowsPublisher
- Super-brain2 Parallel Development Implementation Plan
- CaptureBatchCommand
- steps
- Intent
- 3. Đề xuất khóa quyết định §19 (SP3-0 mục 5)
- _wire_catalog.py
- test_a_retry_in_a_new_process_syncs_cas_before_the_ref
- json
- gate-macos-aggregate
- _init
- test_t8_review_w02_canonical_payload_source.py
- _tls_identity.py
- test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap
- Phát hiện
- Phát hiện cần xử lý
- _LegacyV1ProviderProjection
- worker
- test_conflicting_core_kind_or_holder_name_is_refused
- test_windows_r19_f4_int_rb_hold_and_f5_delete_only_cross_volume
- main.py
- OsAdapters
- threading
- FakeMonotonicClock
- portability
- test_t8_closure_privacy_r3_casefold.py
- TrackingSocket
- test_t8_closure_prequeue.py
- test_any_exception_from_the_real_probe_is_a_reason
- Any
- Phát hiện
- test_windows_missing_root_and_acl_probe_error_fail_closed_across_direct_and_ended_grant_recovery
- GIT_CONFIG_COUNT
- _run_doctor_fix_offline
- assert_unowned_stage_named_case_preserved
- Runbook · `brain doctor`
- Bàn giao SP1 đợt 1: nền tảng storage
- _config
- _next_tick
- Báo cáo re-review độc lập SP3-0 vòng 4
- _SilentRequestParser
- windows
- Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03)
- SignerEnrollment
- StoreKernelTx
- retry-safe-sqlite-migration-check
- test_t8_closure_privacy_r5_paths.py
- gate-windows-aggregate
- matrix
- with
- Báo cáo re-review độc lập SP3-0 vòng 5
- operator_entry.py
- Fix Note · Review độc lập SP3-0 (F1–F6)
- Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7
- Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3
- Review vòng 5 (đóng) · Plan SP1 đợt 2
- test_p2_sp2_m1_native_capture_receipt_verification
- _make_fake_iphlpapi
- gate
- gate-macos-worker
- on
- env
- scope
- on
- _FakeLibproc
- assert_kill_retry_outcome
- Báo cáo re-review độc lập SP3-0 vòng 7
- _arm_cancel_on_delivery
- ShardRunner
- SystemClock
- assert_clean_completed_init
- platform_traits
- SkillDeliveryHeaderView
- Báo cáo re-review độc lập SP3-0 vòng 6
- Kết quả O11a qua OpenRouter
- PathSafety
- test_kernel_job_worker.py
- require_opaque_id
- FakeClock
- AGENTS.md
- CLAUDE.md
- test_canonical.py
- JobExecutor
- WorkspaceBinding
- super-brain2
- SendAttemptTracker
- _Mono
- test_r59_posix_confined_enotdir_and_full_path_errors
- test_windows_m1_workflow_fallback_selector_behavior
- Review trước triển khai · SP1 đợt 2
- _dead_letter
- MonkeyPatch
- record_sends_by_connection
- _DoctorOwnerSession
- _RetryLane
- _daemon_template
- SP3-0 · Fix note sau review toàn bộ SP3
- LedgerEntry
- intercept_sends
- _BusyLock
- assert_not_skill_or_internal_target
- scenario_plan
- test_is_worktree_registered_tolerates_broken_unrelated_worktree_entries
- FixtureDomainProjection
- test_installed_serve_process_wait_ready_requires_tls_handshake_acceptance
- register_outbox_dir_renamer
- _NoPolicy
- _collect_local_refs
- cli_transport_template
- Báo cáo re-review độc lập SP3-0 vòng 8
- inc2_native_owner.py
- O11c · Cửa sổ công việc Super-brain2
- ProcessKilledError
- visit
- test_reservation_table_next_deadline_ns_tracks_active_phases_only
- _install_35ms_filter_hook

## God Nodes (most connected - your core abstractions)
1. `BrainError` - 2198 edges
2. `ErrorCode` - 1510 edges
3. `JsonValue` - 936 edges
4. `os_adapters()` - 799 edges
5. `OsAdapters` - 723 edges
6. `FakeClock` - 650 edges
7. `digest_bytes()` - 442 edges
8. `canonical_json()` - 354 edges
9. `seed_principal_and_credential()` - 326 edges
10. `new_id()` - 311 edges

## Surprising Connections (you probably didn't know these)
- `3.4 Quy tắc nhóm skill, biến thể và gộp trùng (`proposed_pending_review` + `provisional_pending_o11`)` --references--> `SkillRef`  [INFERRED]
  docs/notes/2026-11-26-sp3-o11.md → src/superbrain/core/_kernel_skills.py
- `R3-03 · P2 · Ca đối nghịch ghim bản lịch sử (`epoch=1`) khi head đã tiến (`epoch=2`)` --references--> `SkillRef`  [INFERRED]
  docs/reviews/2026-11-27-sp3-0-rereview-r3-fix-note.md → src/superbrain/core/_kernel_skills.py
- `Ràng buộc chung` --references--> `SkillRef`  [INFERRED]
  docs/superpowers/plans/2026-11-26-sp3-skill-loop.md → src/superbrain/core/_kernel_skills.py
- `I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash` --references--> `ApplyJournal`  [INFERRED]
  docs/superpowers/plans/2026-11-18-sp1-increment3-review-apply.md → src/superbrain/core/proposals.py
- `SP1 increment 2 re-review validation` --references--> `CallContext`  [INFERRED]
  docs/reviews/2026-11-05-sp1-increment2-rereview-validation.md → src/superbrain/core/kernel.py

## Import Cycles
- 2-file cycle: `src/superbrain/storage/_handoff_delivery.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_delivery.py`
- 2-file cycle: `src/superbrain/storage/_handoff_reads.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_reads.py`
- 2-file cycle: `src/superbrain/storage/_handoff_apply.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_apply.py`
- 2-file cycle: `src/superbrain/storage/_handoff_mutations.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_mutations.py`
- 2-file cycle: `src/superbrain/storage/_handoff_headers.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_headers.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_i34_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc4_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/sp2_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_connect.py -> src/superbrain/cli_api/loopback.py -> src/superbrain/cli_api/_loopback_connect.py`
- 2-file cycle: `src/superbrain/composition/_daemon_serve_config.py -> src/superbrain/composition/daemon_entry.py -> src/superbrain/composition/_daemon_serve_config.py`
- 2-file cycle: `src/superbrain/composition/_daemon_session.py -> src/superbrain/composition/_daemon_session_work.py -> src/superbrain/composition/_daemon_session.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_ops.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_work.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/application/_approvals_actions.py -> src/superbrain/application/approvals.py -> src/superbrain/application/_approvals_actions.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_server.py -> src/superbrain/cli_api/_loopback_server_flow.py -> src/superbrain/cli_api/_loopback_server.py`
- 2-file cycle: `src/superbrain/application/_owner_loop_queue.py -> src/superbrain/application/owner_loop.py -> src/superbrain/application/_owner_loop_queue.py`
- 2-file cycle: `src/superbrain/storage/_session_handoffs.py -> src/superbrain/storage/sessions.py -> src/superbrain/storage/_session_handoffs.py`
- 2-file cycle: `src/superbrain/storage/_workspace_projections.py -> src/superbrain/storage/workspaces.py -> src/superbrain/storage/_workspace_projections.py`
- 2-file cycle: `src/superbrain/application/_jobs_settlement.py -> src/superbrain/application/jobs.py -> src/superbrain/application/_jobs_settlement.py`

## Communities (433 total, 96 thin omitted)

### Community 0 - "Scope"
Cohesion: 0.04
Nodes (81): Finding B — Architecture Layer Boundaries (`ports` / `storage` vs `domain`), 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `prepare_task` Degraded Codes for `discover` and `work`, SP2-4 Review Fix Note (`9c4c738` -> Remediation Round 3), 2. Sibling Sweep, 1. Invariant (+73 more)

### Community 1 - "_outbox_seq.py"
Cohesion: 0.05
Nodes (62): default_outbox_dir_renamer(), default_outbox_permissions(), OutboxPermissionsPort, register_outbox_permissions(), merge_acked_ranges(), split_contig_and_sparse(), backfill_binding_digest_if_missing(), binding_row() (+54 more)

### Community 2 - "rendering.py"
Cohesion: 0.04
Nodes (67): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — Header L1/L2 Must Carry Committed `agent_ref` and `observed_ref`, Finding 2 (P2) — L2 `revision_history` Must Include Causal Prior Revisions Within 256 KB Budget Across Restores (+59 more)

### Community 3 - "time"
Cohesion: 0.05
Nodes (32): _trace_abort_all(), _trace_finish(), _trace_join(), _trace_holders(), _trace_started(), _age_ns_darwin(), _age_ns_linux(), _age_ns_windows() (+24 more)

### Community 4 - "FakeClock"
Cohesion: 0.04
Nodes (80): 3. Lens Table (Audited on Both Repaired and Newly Added Surface), 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle, 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle, build_default_handoff_domain(), compute_skill_closure_digest(), compute_session_ref(), clock(), os_() (+72 more)

### Community 5 - "fake_link"
Cohesion: 0.13
Nodes (19): default_data_root(), OsPathSafety, _required(), test_default_data_root(), test_default_data_root_missing_variable(), test_inspection_failure_fails_closed(), lstat(), test_linked_ancestor_is_refused() (+11 more)

### Community 6 - "KindRegistry"
Cohesion: 0.06
Nodes (52): Ledger, counter(), CounterProjection, append_n(), callers_of(), refers(), visit(), capture() (+44 more)

### Community 7 - "test_kernel_daemon.py"
Cohesion: 0.02
Nodes (112): 2. Sibling Sweep, Thứ tự thực hiện 6a–6b, create_daemon_owner_loop(), _factory(), DaemonTestHooks, _artifact_args(), _assert_tcp_listening(), _clone_owner_only_tree() (+104 more)

### Community 8 - "prepare_data_root"
Cohesion: 0.05
Nodes (48): check_history(), _create_directory(), _existing_reserved_entries(), _insecure(), prepare_data_root(), _reject_links(), _require_owner_only(), verify_existing_data_root() (+40 more)

### Community 9 - "test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning"
Cohesion: 0.04
Nodes (11): test_r24_02_secure_directory_pins_handle_identity_before_acl_write(), _spy_chmod(), _spy_fchmod(), _spy_set_handle(), _spy_set_named(), test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning(), _spy_secure_dir(), _spy_set_handle() (+3 more)

### Community 10 - "ApplyJournal"
Cohesion: 0.04
Nodes (119): I3-2 · `ChangeProposal`, hợp nhất file dùng chung và publish theo `ApplyJournal`, _is_applied_rollback_journal(), _project_missing_turns(), _record_failed_journal(), _save_recovery_marker(), _settle_case93_ended_grant(), _verify_applied_on_disk(), _verify_rolled_back_on_disk() (+111 more)

### Community 11 - "permissions.py"
Cohesion: 0.09
Nodes (13): _is_reparse_or_link(), _non_symlink_tree(), _pin_directory_identity(), _pin_file_identity(), _pinned_dir_identity(), _pinned_file_identity(), posix_pinned_restore_file_mode(), win_pinned_restore_file_acl() (+5 more)

### Community 12 - "ApprovalMessage"
Cohesion: 0.02
Nodes (88): I3-5 · Trang duyệt `review_web`, cài rule §7.4 và bàn giao sang Đợt 4 / SP2, create_bootstrap_proposal(), _validate_abs_path(), _validate_turn_approval(), _conflict(), _invalid(), ReviewApplyService, TargetBasePrecondition (+80 more)

### Community 13 - "os_adapters"
Cohesion: 0.05
Nodes (77): Writer lock, Các điểm plan đã đúng, đối chiếu với code, os_adapters(), acquire_writer(), LockState, os_(), os_(), backup_with_a_later_live_blob() (+69 more)

### Community 14 - "test_i4_r4_remediation.py"
Cohesion: 0.06
Nodes (42): _checkout(), _doctor_jobs(), _doctor_runs(), _job_payload(), _ReadGate, _brief(), _complete_checkout_run(), _data() (+34 more)

### Community 15 - "SessionStore"
Cohesion: 0.06
Nodes (28): bind_capture_batch_sessions(), capture_continuity_hooks(), bind(), _DeniedTaskOwnerReads, test_owner_loop_retries_a_refresh_after_the_binding_authority_reads_again(), _ingest(), _refreshed(), _still_pending() (+20 more)

### Community 16 - "KindRegistry"
Cohesion: 0.03
Nodes (77): Migrate, Bàn giao đợt 1, File Structure, Global Constraints, Phạm vi của đợt 1, Quyết định chốt trong plan này, Review Focus, Review vòng 3 (+69 more)

### Community 17 - "Path"
Cohesion: 0.08
Nodes (47): SP2-5 · Adapter Claude Code & Codex, xác minh lớp 2 (`NativeHostReceipt`) và diễn tập M1, aggregate_partition_receipts(), _assert_observed_worker_reads(), _build_r42_binding_fixture(), _create_cyclic_link_pair(), _forbidden_io_events(), _make_dir_link(), _make_worker_attempt() (+39 more)

### Community 18 - "KernelIdempotencyStore"
Cohesion: 0.08
Nodes (10): _CallableMonotonicClock, _verify_domain_pair(), KernelBlobStager, KernelIdempotencyStore, _after(), _before(), advance_c4_hwm(), has_legacy_incomplete_settled_projections() (+2 more)

### Community 19 - "restore_store"
Cohesion: 0.03
Nodes (109): 5.1 Thứ tự phụ thuộc với SP1 Đợt 3 (`I3`), 1. Ma trận Restore đa kho & Epoch (`SP3-2`, ca §20 số 83, 84, 96), 2. Ma trận Version Fence (`SP3-2` / `SP3-6`, Review Lens #3), SP3 Restore, Version Fence & Crash Matrix (Thiết kế SP3-0), 1.3 Kiểm kê điểm nối (seam) trên SP2-5 (`6cba78a`) và hai mở rộng cần cho SP3, 3.2 Bảng trạng thái đầy đủ của một Skill Revision (`spec_locked` + `proposed_pending_review`), Xử lý review kế hoạch SP1 đợt 3 và SP2 · 18/11/2026, Đối chiếu 11 lens (+101 more)

### Community 20 - "ArtifactReadAck"
Cohesion: 0.08
Nodes (20): I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`), I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills, Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`), Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission, Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay, Important #9 (I11) — `context_budget_tokens` Enforcement on Replay Renders, Important Findings, 4. Important #2 (I7) — Immutable Outcome Checkout Provenance (+12 more)

### Community 21 - "staged"
Cohesion: 0.17
Nodes (12): FlakyMoveFileEx, staged(), test_flush_file_full_fsyncs_the_whole_file(), test_persistent_sharing_violation_is_filesystem_busy(), test_publish_io_error_is_brain_error(), test_publish_moves_bytes_and_leaves_no_staging(), test_publish_replaces_existing_final(), test_transient_sharing_violation_is_retried() (+4 more)

### Community 22 - "test_windows_r18_f4_executor_post_harden_and_post_move_rechecks"
Cohesion: 0.03
Nodes (53): _r18_swap_same_bytes(), test_r22_01_case93_startup_settlement_verifies_hold_custody(), _crash_apply(), _crash_case93_before_journal_close(), _done_utc(), test_windows_r18_f1_probe_acl_and_post_rename_revert_errors(), _acl_fail(), _acl_swap_tgt() (+45 more)

### Community 23 - "ResourceDigest"
Cohesion: 0.06
Nodes (83): Task 4 · Dispatch, idempotency và deadline state machine, Thứ tự thực hiện 4a–4c, ResourceDigest, is_verified_l1_send(), insert_send_attempt_row(), clock(), _count_rows(), _desc() (+75 more)

### Community 24 - "ApprovalChannel"
Cohesion: 0.03
Nodes (49): I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`, AdapterBootstrapPlanner, _commit_proposal_action(), _prepare_enroll(), _prepare_proposal_action(), _prepare_restore(), OperatorService, _checked_on_owner() (+41 more)

### Community 25 - "os_adapters"
Cohesion: 0.03
Nodes (96): digest_bytes(), OutboxSpool, _write_two_call_artifacts(), _ack(), _bucket_keys(), _enqueue_hook(), _has_v4_artifact(), _invoke_stream_op() (+88 more)

### Community 26 - "test_i4_owner_thread_remediation.py"
Cohesion: 0.04
Nodes (72): Ready, raw(), _raw_tls_post_after_identity(), _post_tls(), _acl_or_mode(), _running_serve(), _bg(), _on_ready() (+64 more)

### Community 27 - "_Env"
Cohesion: 0.05
Nodes (46): StagedKernelStore, _post_tls(), _restore_msg(), _ssh_sig_b64(), _run_online_restore(), _cli(), _commit_other_owner_runs(), _op() (+38 more)

### Community 28 - "BrainError"
Cohesion: 0.03
Nodes (93): C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads, M1 — JSON Schema vs Runtime `SkillPatchInput` Divergence, 5. P3 (M1) — Base64 Trailing Newline Rejection in `schemas/mcp-tools-v2.json`, 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), _parse_resume_ref(), _parse_seen_refs(), _not_found(), settle_usage() (+85 more)

### Community 29 - "RiskResource"
Cohesion: 0.05
Nodes (63): merge_json_keys(), TargetWriteInput, RiskResource, publisher(), _r18_seed_hardened_planned(), _harden_crash(), _sign_proposal_msg(), test_r21_04_interrupted_rollback_settled_hold_rejects_rep_fallback() (+55 more)

### Community 30 - "parametrize"
Cohesion: 0.03
Nodes (24): test_r21_01_verified_move_to_backup_compensating_revert_gates(), _mut_on_bak_move(), _q25(), _stop_after_rep_pub(), _stop_before_rb_bak(), test_r21_02_forward_continue_resume_restores_file_mode(), _check_q25_per_phase(), test_r21_05_resolve_entry_staging_dir_checks_final_staging_volume() (+16 more)

### Community 31 - ".at"
Cohesion: 0.03
Nodes (98): 3. Lens Table (Audited on Both Repaired and New Surface), 6. Important #4 (I9) — Frozen `bd4ef4b` Version Fence Contract & Probe Oracle, 5. Important #4 (I9) — Accurate `recover_interrupted_swaps` Contract, R7 Doc & Symmetric `bd4ef4b`/`04e51fc` Probes, 3. P2 (I9) — Frozen `04e51fc` `(12, 9)` Backup Probes & `bd4ef4b` `READY` Swap Tree Verification, 4. P2 (I9) — Distinct `READY` Swap Oracle & 3-Field `writer.lock` Monotonicity (`test_sp3_skill_restore.py`), 6. C1 Short-Circuit Ordering (`_policy_skills_snapshot.py`), 4. P2 (I9) — Per-Field Independent `writer.lock` Monotonicity Oracle (`test_sp3_skill_restore.py`), classify_policy_change_risk() (+90 more)

### Community 32 - "._enqueue_record"
Cohesion: 0.11
Nodes (4): default_outbox_file_lock(), OutboxFileLockPort, register_outbox_file_lock(), prepare_outbox_frame_bytes()

### Community 33 - "PolicyApplyAuthority"
Cohesion: 0.04
Nodes (26): SharedConfigMergerAdapter, PolicyApplyAuthority, _make_dir_link(), _seed_diagnostic_root(), test_bootstrap_service_and_cli_create_high_risk_proposal_without_writing_checkout(), test_doctor_strictly_readonly_and_surfaces_handover_states_drift_and_locks(), _Ctx, rctx() (+18 more)

### Community 34 - "FakeClock"
Cohesion: 0.06
Nodes (56): ContinuityWorkerCoordinator, _session_store_factory(), SessionStore, _cells_containing(), _create_loop_cfg(), _ev(), _open_rt(), _record_sentinel_events() (+48 more)

### Community 35 - "test_r55_codex_r48_rollback_remediations"
Cohesion: 0.04
Nodes (21): _install_acl_write_spies_r30(), _spy_handle(), _spy_named(), test_r27_01_simultaneous_anchor_and_candidate_volume_shift_writes_zero_acls(), _stat_shifted(), _cross_same_vol(), test_r30_01_parent_pin_required_before_open_blocks_vanished_reappeared_and_none_pin(), _run_cross_vol() (+13 more)

### Community 36 - "JobService"
Cohesion: 0.03
Nodes (34): ContinuityExecutorPort, _cutoff_from_payload(), _parse_iso_utc(), _task_id_from_payload(), _conflict(), _invalid(), JobService, cancel() (+26 more)

### Community 37 - "test_apply_backup_mode.py"
Cohesion: 0.06
Nodes (31): encode_journal(), _dacl_sddl(), _pending_nonce_count(), _policy_trust_generation(), _set_conditional_dacl(), _sign_restore_payload(), _sign_restore_payloads(), test_doctor_snapshot_leaves_the_data_root_owner_only_under_a_permissive_umask() (+23 more)

### Community 38 - "os"
Cohesion: 0.04
Nodes (68): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V4 & W1 (P1): `hook_entry.py` Atomic Append & Bug-Proof Testing, Optimization phụ trợ cho `SP2-V10-03` (`outbox.py`), Tóm Tắt Khắc Phục V1–V5 và W1–W4, probe_outbox_readonly(), _write_static_log() (+60 more)

### Community 39 - "_policy_approvals.py"
Cohesion: 0.03
Nodes (65): _validate_checkout(), ErrorCode, ApprovalReceipt, effective_risk(), Layer2State, RecoveryGrant, ApplyTurnIntent, is_uuid() (+57 more)

### Community 40 - "RiskLevel"
Cohesion: 0.07
Nodes (37): I3-1 · Signer, cổng duyệt ba lớp và khởi tạo kho (`brain init`), classify_proposal_risk(), _invalid(), int_field(), invalid_input(), mapping_field(), parse_ssh_public_key(), strict_b64url_decode() (+29 more)

### Community 41 - "test_signer_and_layer2_authority.py"
Cohesion: 0.15
Nodes (28): Review Focus, ctx(), Ctx, _expect(), _intent_count(), _issue(), _KilledBetweenWrites, _layer2() (+20 more)

### Community 42 - "test_doctor_fail_closed_security_anti_fallback_and_lock_probe_ordering"
Cohesion: 0.06
Nodes (36): InitReport, _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _init_store_with_tls(), _running_serve(), _bg(), _on_ready() (+28 more)

### Community 43 - "run_gate"
Cohesion: 0.04
Nodes (63): _aggregate_main(), _check_suite_attrs(), _ConfinedDir, _Evidence, EvidenceDirError, _GateIoStatusBlock, _GateIoStatusUnion, _GateObjectAttributes (+55 more)

### Community 44 - "Path"
Cohesion: 0.08
Nodes (32): _make_dir_link(), _patch_scandir_entry_stat(), _reparse_file_stat(), _subtree(), test_r7_adapter_problems_survives_vanish_and_recreate(), test_r7_control_existing_not_found_with_denied_lstat_still_fails_closed(), test_r7_control_probe_and_problems_fail_closed_on_recreated_junction(), test_r7_control_vanished_and_recreated_junction_fails_closed() (+24 more)

### Community 45 - "FixtureKernelDomain"
Cohesion: 0.17
Nodes (30): _count_rows(), _desc(), _expect_err(), _expect_ok(), _open_fixture_runtime(), RecordingObserver, _register_ws(), test_expired_queued_request_never_commits() (+22 more)

### Community 46 - "KernelTx"
Cohesion: 0.05
Nodes (47): I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub, resolve(), admit_client_sources(), admit_source_snapshot(), _commit_delivery(), commit_new_labeled_delivery(), _deadline(), aggregate_delivery_fields() (+39 more)

### Community 47 - "enqueue_job"
Cohesion: 0.06
Nodes (61): Bản đồ file và phụ thuộc, Phạm vi và handoff, Review Focus, SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan, T0 · Spike native trước khi chốt transport và schema, Task 5 · Durable jobs và recovery, Ánh xạ §20 và điều kiện đóng, RecoveryCounts (+53 more)

### Community 48 - "test_kernel_native_receipt_contract.py"
Cohesion: 0.03
Nodes (127): 1. Quy tắc xin phép D8 trước khi chạm host thật, 2. Bảng Q4 · Tách biệt kết quả lịch sử T0 và verdict Task 9, 3. Quy trình chuẩn bị môi trường owner và preflight trước probe, 4. Các bước chạy kiểm chứng trên từng host được duyệt (D2 + D3), 5. Phân loại lỗi, redaction và quy tắc stop/cleanup, Checklist kiểm chứng kết nối native · SP1 đợt 2 (Task 9), Kiểm soát rò rỉ dữ liệu trong evidence, Mã trạng thái và stage lỗi chuẩn (+119 more)

### Community 49 - "parse_json"
Cohesion: 0.03
Nodes (63): digest_json_value(), revision_conflict(), remove_json_slices(), verify_legacy_slice(), merge_json_multi_keys(), _parse_json_root(), remove_json_keys(), _set_json_path() (+55 more)

### Community 50 - "open_runtime"
Cohesion: 0.04
Nodes (101): Backup, Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2), Capture Outbox và Ingest (`SP2-2`), Cách đọc bảng, Doctor `--fix` (SP1 đợt 4, I4-4), Hai điều ghi rõ, Handoff commit và C5 response flush (`SP2-4`), Job, accounting và revoke (SP1 đợt 2, Task 8.3) (+93 more)

### Community 51 - "privacy.py"
Cohesion: 0.04
Nodes (40): _compile_policy(), _CompiledPolicy, _count_elements(), _entropy_weights(), _entropy_weights_table(), _exact_json_bytes(), _glob_units(), _unit_regex() (+32 more)

### Community 52 - "DaemonDoctorRunner"
Cohesion: 0.04
Nodes (20): capture_doctor_fences(), _CompletedDoctorProbe, DoctorFences, resolve_store_owner(), verify_doctor_snapshot_fences(), DaemonDoctorRunner, _due(), prepare_report() (+12 more)

### Community 53 - "doctor_entry.py"
Cohesion: 0.04
Nodes (56): _discard_stage(), _missing_error(), publish_new_owner_file(), _read_checked_file_bytes(), read_client_ca(), read_client_credential(), read_client_endpoint(), read_client_profile() (+48 more)

### Community 54 - "CallResult"
Cohesion: 0.04
Nodes (19): KernelDeadlineCoordinator, SubmittedKernelRequest, submit_capture_batch(), _run_capture(), _coerce_scope_key(), _deliver_settled(), enter_commit(), invoke_response_callback() (+11 more)

### Community 55 - "test_gate_receipt.py"
Cohesion: 0.05
Nodes (66): Fix note · `SP2-958A683-P2` (Loại bỏ prefilter substring thô trước `ast.parse` ở các oracle kiểm tra AST), build_receipt(), _estimated_file_cost_ms(), InterpreterInfo, parse_collected(), partition_files(), PhaseResult, shard_files() (+58 more)

### Community 56 - "test_t8_review_p01_r3_spellings.py"
Cohesion: 0.05
Nodes (61): _corpus(), _filter(), _long_hit(), _long_miss(), _policy(), _short_twin(), test_n01_n1_64_kib_text_of_many_wrapped_tokens_is_fast(), test_n01_n1_long_fixtures_are_on_the_right_side_of_the_reference() (+53 more)

### Community 57 - "ProducerCaptureGap"
Cohesion: 0.03
Nodes (47): _invalid(), _raise_bad_bool(), CaptureIngestService, parse_capture_batch_ack(), _merge_acks(), SafePayload, normalize_capture_record(), partition_pending_for_batch() (+39 more)

### Community 58 - "test_kernel_lineage.py"
Cohesion: 0.14
Nodes (13): evaluate_egress_eligibility(), lineage_field(), redact_lineaged_field(), LineagedField, _Policy, _ref(), _Restrictions, test_egress_denied_for_unknown_disabled_missing_or_foreign_sources() (+5 more)

### Community 59 - "KernelRecord"
Cohesion: 0.06
Nodes (27): _apply(), lease(), prune(), start(), _lease_meta(), complete(), reserve(), settle() (+19 more)

### Community 60 - "test_t9_gate_job_drain.py"
Cohesion: 0.12
Nodes (16): _win32_close_job(), ApiCall, JobOs, test_already_gone_process_is_not_an_unknown_live_process(), test_empty_job_closes_without_process_waits(), test_handle_close_failure_still_attempts_all_owned_handles_then_refuses(), test_invalid_or_duplicate_process_identity_never_opens_a_handle(), test_job_close_observes_all_processes_beyond_one_win32_wait_group() (+8 more)

### Community 61 - "PrivacyFilter"
Cohesion: 0.08
Nodes (41): PrivacyFilter, FilterPolicy, _filtered_text(), test_empty_or_raw_at_username_credential_like_url_never_keeps_the_password(), test_empty_or_raw_at_username_forms_stay_linear_and_never_keep_the_password(), test_long_username_credential_like_url_never_keeps_the_password(), test_ordinary_prose_using_the_word_token_is_preserved(), test_recognised_auth_scheme_credential_is_redacted_whatever_its_charset() (+33 more)

### Community 62 - "KernelBridge"
Cohesion: 0.09
Nodes (3): KernelBridge, KernelStorePort, StrictKernelStore

### Community 63 - ".test_shutdown_drains_with_one_grace_and_closes_transport"
Cohesion: 0.02
Nodes (33): Phụ lục A: Script chẩn đoán (không giới hạn thời gian, đủ JUnit), Phụ lục B: Quy trình đo cặp A/B, Quy tắc bắt buộc (áp dụng cho mọi task), Task 0: Đo baseline cặp A/B và khóa môi trường đo, Task 1: Ổn định các test đang fail hoặc chập chờn dưới tải, Task 3: Kiểm lại toàn bộ sau mỗi batch, Task 4: Biên dịch bytecode lúc cài môi trường gate (chỉ làm sau khi reviewer duyệt), Task 5: Cân lại trọng số shard (làm cuối cùng) (+25 more)

### Community 64 - "test_i4_r3_remediation.py"
Cohesion: 0.03
Nodes (78): _base_utc_now(), _apply_dh_variant(), _assert_no_rotation_write(), _CountingSupervisor, _data(), _Env, _Gate, _inject() (+70 more)

### Community 65 - "OwnerSession"
Cohesion: 0.08
Nodes (3): OwnerSession, teardown_on_owner(), ShutdownReport

### Community 66 - "_observe_raw_file_io"
Cohesion: 0.04
Nodes (60): _all_pin_probes_blocked(), _dispatch_raw_io_audit(), _extract_nt_object_name(), _fd_final_path(), _is_confined_posix_leaf_open(), _observe_raw_file_io(), _audit_cb(), _maybe_wrap_stream() (+52 more)

### Community 67 - "test_cas.py"
Cohesion: 0.08
Nodes (52): CAS, Store, seed_store(), capture(), policy(), raising(), fn(), staging_dir() (+44 more)

### Community 68 - "test_i4_vanished_entry_walk.py"
Cohesion: 0.08
Nodes (37): tighten_data_root_permissions(), test_r7_control_static_access_denied_at_set_security_fails_closed(), _clean_tree(), _deny(), _matches(), _patch_get_security(), wrapper(), _patch_scandir() (+29 more)

### Community 69 - "json_hook_groups.py"
Cohesion: 0.07
Nodes (37): check_clean_text(), invalid_config(), _argv_runs_hook(), _current_part(), _event_list(), extract_hook_groups(), _is_legacy_object(), is_managed_group() (+29 more)

### Community 70 - "KernelTx"
Cohesion: 0.03
Nodes (39): 3. Danh mục Crashpoint thực thi SP3-2 / SP3-3 (đồng bộ `docs/design/sp1-crash-table.md`), Cập nhật tham chiếu SP2-5, Fix Note · Re-review SP3-0 Vòng 2 (R2-01..R2-05), R2-02 · P2 · Đọc lại revision còn tồn tại trong snapshot theo `revision_epoch` lúc commit, R2-03 · P2 · Oracle O5 chỉ dùng lesson `active` và tính ngân sách theo payload L0 thực tế, R2-04 · P1 · Phục hồi `skill_activate` kiểm quyền hiện hành và phân biệt đã commit, R2-05 · P2 · Pin trong fixture dùng `SkillRef` đầy đủ kèm ca khác epoch, C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of` (+31 more)

### Community 71 - "test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation"
Cohesion: 0.07
Nodes (39): CaptureHarnessDoctorStatus, OutboxReplayResult, _StubOutboxReplay, _assert_surface_shape(), _base_utc_now(), _bound_receipt(), _call_operator_json(), _check_dict_by() (+31 more)

### Community 72 - "test_kernel_receipts.py"
Cohesion: 0.13
Nodes (30): ack(), artifact_args(), attempt_binding(), attempts(), call(), code(), digest_pairs(), ok() (+22 more)

### Community 73 - "pytest"
Cohesion: 0.03
Nodes (53): create_store_tls(), _b64u(), test_json_merger_preserves_siblings_detects_conflicts_and_removes_u1(), test_mergers_reject_bom_and_nul_bytes(), test_toml_merger_preserves_comments_whitespace_and_u1_edits(), _ssh_enrollment(), test_bootstrap_templates_embed_section_7_4_handoff_rules_and_nonblocking_hooks(), _write_test_profile() (+45 more)

### Community 74 - "test_durable.py"
Cohesion: 0.10
Nodes (33): DurabilityTier, DurablePublisher, assert_io_error(), publisher_with(), raising(), test_detect_fs_never_raises_for_missing_path(), test_detect_fs_reports_this_machine(), test_durability_never_raises_on_symlink_loop_in_onedrive_path() (+25 more)

### Community 75 - "JobRecord"
Cohesion: 0.09
Nodes (15): InvocationRecord, InvocationState, JobRecord, _accounting_state(), _bounded(), _epoch(), _invocation(), _job() (+7 more)

### Community 76 - "test_t8_review_w01_canonical_reuse.py"
Cohesion: 0.09
Nodes (21): DedicatedOwnerHarness, test_commit_continues_after_unknown_response(), _hook(), test_deadline_racing_enter_commit_has_one_response(), test_duplicate_responds_while_owner_commit_is_blocked(), test_prequeue_auth_and_hmac_do_not_call_policy_store_while_owner_is_blocked(), _active_key(), _args() (+13 more)

### Community 77 - "test_sp2_5_production_wiring.py"
Cohesion: 0.05
Nodes (65): compute_harness_config_digest(), read_daemon_config(), run_doctor(), reconcile_harness_layer2_in_policy(), os_(), _build_receipt(), _capture_event_row(), _read() (+57 more)

### Community 78 - "test_i4_r7_leased_payload_settlement.py"
Cohesion: 0.09
Nodes (29): _break_payload(), _doctor_payload(), _durable(), _failing_blob_open(), _lease_and_resolve(), _row(), _seed(), test_r7_01_control_missing_or_corrupt_blob_keeps_integrity_failure_contract() (+21 more)

### Community 79 - "_settle_scenario"
Cohesion: 0.07
Nodes (35): enqueue(), retry_backoff(), blob_path(), _read(), test_a2_3_attempt_3_retryable_end_failed_dead_letter_wakes_immediately(), _transient_snap(), _op(), _fault_claim_read() (+27 more)

### Community 80 - "application/doctor.py"
Cohesion: 0.10
Nodes (19): _as_list(), check_daemon(), check_harness_and_subsystems(), check_identity(), check_permissions_privacy_retention(), CheckBuilder, clip_report_str(), DoctorCheckItem (+11 more)

### Community 81 - "TransportTemplate"
Cohesion: 0.08
Nodes (33): _artifact(), _binding(), _call_idempotent_with_uncertain_retry(), _canary_evidence(), CapturedMcpSession, _error(), _evidence(), _external_connections() (+25 more)

### Community 82 - "_owner_loop_queue.py"
Cohesion: 0.15
Nodes (10): _invoke_user_cb(), is_collecting_deferred_callbacks(), _make_future_cbs_thunk(), _run(), safe_cancel(), safe_set_exception(), safe_set_result(), _forward() (+2 more)

### Community 83 - "permissions.py"
Cohesion: 0.09
Nodes (16): _permission_guard(), _allowed_aces(), _ancestors(), _current_user_sid(), _decode_allowed_aces(), _inspect_error(), _iter_non_link_paths(), owned_by_current_user() (+8 more)

### Community 84 - "WriterLease"
Cohesion: 0.06
Nodes (56): 5. P2 (I9) — Historical Binary Entrypoint Alignment in Crash Matrix & Frozen-Binary Staging Guarantees (`sp3-restore-and-crash-matrix.md`, `test_sp3_skill_restore.py`), 6.1 Original RED (observed on Round 8 test cases BEFORE Round 8 `src/` / `docs/` edits), 6.2 Final GREEN & Static Checks (after all edits and mutation restorations), 6. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, SP3-6 Codex Round 7 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 5. P3 (I9) — Align `sp3-restore-and-crash-matrix.md:49` with `sp1-crash-table.md:214` on `READY` Creation Timing (`sp3-restore-and-crash-matrix.md`), Task 14: Hoán đổi, phục hồi dưới lease, restore kho và restore policy, DataRoot (+48 more)

### Community 85 - "test_t9_client_sighting.py"
Cohesion: 0.17
Nodes (19): _closure_fn(), _conn_state(), hooks(), _patch_libproc_cdll(), _safe_identity_hooks(), _ScanLibproc, test_equal_monotonic_tick_closing_before_sighting_is_rejected(), test_equal_monotonic_tick_sighting_before_closing_stays_bound() (+11 more)

### Community 86 - "get_shared_t7_transport_template"
Cohesion: 0.10
Nodes (25): Endpoint, test_sp2_2_wheel_crash_matrix(), test_sp2_2_wheel_crash_omission_detection(), test_sp2_3_wheel_crash_matrix(), test_sp2_4_wheel_crash_matrix(), assert_request_crashed(), run_marked(), _pump() (+17 more)

### Community 87 - "schema.py"
Cohesion: 0.09
Nodes (45): Review vòng 2, Ánh xạ review plan → bản sửa, ensure_readable(), ensure_writable(), initialize(), connect(), checkpoint_and_remove_wal(), make_db_with_meta() (+37 more)

### Community 88 - "test_i2_close_01_wire_replay.py"
Cohesion: 0.18
Nodes (24): _admit_q(), _assert_replay_and_conflicts(), _assert_size_cap_rejected(), _call_at_bytes(), _ctx(), _envelope_at_bytes(), _expect_conflict(), _expect_ok() (+16 more)

### Community 89 - "test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises"
Cohesion: 0.06
Nodes (62): SourceIdentity, build_perf_receipt(), build_privacy_corpus_sample(), build_unclosed_private_tail_sample(), build_wire_privacy_sample(), _corpus(), evaluate_cold_client_probe(), evaluate_privacy_probe() (+54 more)

### Community 90 - "BoundedJsonWorker"
Cohesion: 0.09
Nodes (5): BoundedJsonWorker, _terminate(), WorkerFailure, _Probe, _spawn()

### Community 91 - "Runtime"
Cohesion: 0.13
Nodes (52): Task 3 · Workspace identity, privacy và lineage, resolve_binding(), resolve_task_binding(), WorkspaceSelector, Runtime, StoreWorkspaceMirror, _AmbiguousPolicy, dan() (+44 more)

### Community 92 - "inc3_i34_crash_cases.py"
Cohesion: 0.12
Nodes (14): Bảo đảm của chính ma trận, 3. Đối Chiếu T01–T50 và Bảng Nghiệm Thu A1–A7 (Số Liệu Thật `claude-r11-diag` -> `diag-remediate-v11`), Bảng Tiêu Chí A1–A7 Cho Các File Đã Sửa Trên `remediate-runtime-opt`, drop_episode(), test_crash_case(), test_every_known_crashpoint_has_a_case_and_a_doc_row(), test_kernel_cases_keep_operation_at_crashpoint_ids_and_all_run(), test_matrix_detects_a_removed_crashpoint() (+6 more)

### Community 93 - "test_loopback_frames.py"
Cohesion: 0.03
Nodes (62): FramedReader, _has_forbidden_ctl(), HttpFramingError, _remaining_seconds(), RequestHead, ResponseHead, _validate_framed_headers(), _validate_header_line() (+54 more)

### Community 94 - "test_remediation_i2_t3_lineage.py"
Cohesion: 0.13
Nodes (45): binding_lineage_ref(), field_path_digest(), SourceRestrictionPort, KernelWorkspaceStore, StoreSourceRestrictions, partial(), _artifact(), _assert_structural_uniqueness() (+37 more)

### Community 95 - "reopen_kernel_job_runtime"
Cohesion: 0.07
Nodes (78): reconcile_and_classify_journals(), RecoveryReport, StoreProposalAdapter, _apply(), _apply_json_slice_and_customize_live(), _dacl_snapshot(), _data_root_problems(), _mode() (+70 more)

### Community 96 - "Path"
Cohesion: 0.16
Nodes (22): _assert_traced_durability_pragmas(), _build_uncheckpointed_wal_root(), reset_wal_without_shm(), _find_snapshot_connection(), _install_sqlite_tracer(), tracing_connect(), _make_probe_apply(), _make_traits() (+14 more)

### Community 97 - "test_cas_gc.py"
Cohesion: 0.14
Nodes (21): GcReport, blob_file(), _Busy, gc_once_before_first_hold(), GcRace, hold(), store(), test_gc_between_put_of_aged_existing_blob_and_hold_never_leaves_dangling_ref() (+13 more)

### Community 98 - "_grant_wide_access"
Cohesion: 0.09
Nodes (22): _grant_wide_access(), _clean_subtree(), _raise_not_found_variant(), _RawPosixEnoentOSError, _RawWinNotFoundOSError, test_r7_control_vanished_and_recreated_widened_is_repaired_and_reported(), _act(), _act() (+14 more)

### Community 99 - "test_capture_envelope_and_privacy.py"
Cohesion: 0.04
Nodes (55): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W4 (P3): Khóa Schema Dict Seed Outbox (`test_capture_envelope_and_privacy.py:991`), _hard_exit(), main(), _body(), _log() (+47 more)

### Community 100 - "Inc2ChildProcess"
Cohesion: 0.11
Nodes (5): test_t9_r05_inc2_child_suspended_spawn_and_early_launcher_exit_cleanup(), ChildOutcome, Inc2ChildProcess, test_posix_cleanup_cannot_signal_unowned_inner_process(), test_posix_cleanup_verifies_its_direct_child()

### Community 101 - "test_remediation_c01_wal_admission.py"
Cohesion: 0.11
Nodes (30): a_link_named_like_a_leftover_is_not_followed(), assert_normal_data_intact(), database(), kill_a_reader(), leftovers(), make_directory_link(), seeded_root(), test_a_junction_named_like_a_reader_leftover_is_not_followed() (+22 more)

### Community 102 - "harness/_common.py"
Cohesion: 0.09
Nodes (18): _codex_rule_file_digests(), compute_checkout_config_digest(), ClaudeCodeCaptureAdapter, CodexCaptureAdapter, adapt_harness_event(), AdaptedCaptureEvent, _digest_field(), extract_recipient_profile() (+10 more)

### Community 103 - "test_kernel_privacy.py"
Cohesion: 0.08
Nodes (45): project_manual_submission(), _apply(), _assert_no_canary(), _assert_safe_error(), _StepClock, test_acronym_and_digit_word_boundaries_split_sensitive_keys(), test_adversarial_inputs_stay_within_local_budget(), test_aws_access_key_id_is_redacted() (+37 more)

### Community 104 - "test_t8_closure_privacy.py"
Cohesion: 0.09
Nodes (40): _boundary_us(), _check_near_misses(), _check_patterns_redacted(), _components(), _concrete_component(), _corpus(), _entropy_failures(), _filtered() (+32 more)

### Community 105 - "PolicyStore"
Cohesion: 0.08
Nodes (4): PolicyStore, _validated_payload(), v5_ready_stage_clone(), _V5ReadyTpl

### Community 106 - "core/kernel.py"
Cohesion: 0.03
Nodes (69): Manifest trích xuất, _mask_fs_paths(), _reject_nonfinite(), canonical_digest(), canonical_json(), validate_json(), restore_subject_id(), apply_credential_capability_bindings() (+61 more)

### Community 107 - "OsLockFactory"
Cohesion: 0.23
Nodes (4): OsLockFactory, _OsLockHandle, _Overlapped, _probe_held_os()

### Community 108 - "seed_repo_grant"
Cohesion: 0.09
Nodes (27): CaptureProducerBinding, test_capture_events_route_capability_separation_and_digest_gate_on_live_server(), _publish_cap_auth(), send(), _auth_for(), _health_call(), _health_ctx(), _make_bridge_env() (+19 more)

### Community 109 - "test_r24_01_backup_stat_brain_io_error_preserves_rolling_back_for_retry"
Cohesion: 0.06
Nodes (20): _stage_interrupted_finish_revert_hardlink(), test_r21_03_unlink_sync_durability_across_startup_grant_changes(), _fail_sync(), test_r22_04_keep_existing_backup_stat_parent_and_recovery_report(), _fail_sync_dir(), _harden_crash_r22(), test_r23_02_backup_content_read_io_error_preserves_backup_path(), _crash_after_move_to_rb_bak() (+12 more)

### Community 110 - "Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan"
Cohesion: 0.05
Nodes (40): 1. Fix Notes Đầy Đủ Theo 11 Thấu Kính (`skills/review-lens/SKILL.md`), 2. Kết Quả Cân Chỉnh Task 5 (`scripts/gate.py` `_HEAVY_FILE_COST_MS`), 4. Kết Quả Gate Đã Đo Trên `5ee4f35` Và Bước Nghiệm Thu Sau Vá W3, Báo Cáo Khắc Phục Kiểm Tra Độc Lập & Đo Lường Thực Tế (`remediate-runtime-opt`), Bước tiếp theo ngay sau commit vá AST prefilter:, Finding SP2-1D20C1C-P2 (P2): Bỏ Qua Kiểm Tra Quyền Thư Mục Đích Xuất Hiện Sau `_scan_outbox` (`outbox.py:428-436`), Finding SP2-V10-01 (P1): Khôi phục oracle near-deadline `100 ms` & kiểm PID thiếu/mất (`test_kernel_native_receipt_contract.py:5683`), Finding SP2-V10-01 & SP2-V10-02 & SP2-V10-03 (Khép Biên Bản Thẩm Định v10 `f5eab59`) (+32 more)

### Community 111 - "LoopbackServer"
Cohesion: 0.08
Nodes (7): 1. Invariant, 3. Lens table, Finding Reseal2-P2a (P2): Vòng Đời Kết Nối Trong Ca Đối Chứng Lookup PID (`test_kernel_native_receipt_contract.py`), _abandon_reply_future(), _accept_loop(), LoopbackServer, _validate_stop_deadline()

### Community 112 - "test_remediation_c08_gate_environment.py"
Cohesion: 0.08
Nodes (32): acceptance_paths(), assess_environment(), collect_environment(), assess(), EnvironmentFacts, RootFacts, facts(), FakeProbe (+24 more)

### Community 113 - "application/skills.py"
Cohesion: 0.02
Nodes (74): 3.9 Kiểm soát DTO có cấu trúc ở tầng `application/` (lót đường Dashboard chỉ-đọc), I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden), I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage, M3 — `validate_skill_patch` no-op contentless patches & closure size check, I5 — Selection vs Delivery & Commit Eligibility Divergence, 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`), SP3-1 · Khóa wire v2 và mô hình miền, guess_mime() (+66 more)

### Community 114 - "_policy_accounting.py"
Cohesion: 0.10
Nodes (14): require_decimal(), accounting_schema_ready(), AccountingInvocationRecord, AccountingLockRecord, canonical_decimal(), _committed_sum(), _decode_inv(), _decode_lock() (+6 more)

### Community 115 - "_ArbiterTestSession"
Cohesion: 0.06
Nodes (6): _arbiter_test_config(), _ArbiterTestSession, _CountingMonotonicClock, test_owner_loop_arbiter_non_real_clock_safety(), _factory_b(), test_owner_loop_arbiter_wait_uses_shared_cutoff_and_rechecks_after_wake()

### Community 116 - "test_remediation_c08_r6_root_itself.py"
Cohesion: 0.15
Nodes (23): test_a_trusted_shared_root_below_a_linked_ancestor_remains_accepted(), test_an_absent_root_below_a_regular_file_is_not_accepted(), test_an_ordinary_vietnamese_space_path_remains_accepted(), test_forbidden_windows_raw_syntax_is_not_admitted(), environment_of(), grant(), path_entry(), reasons_naming() (+15 more)

### Community 117 - "Scope"
Cohesion: 0.03
Nodes (44): 2. Sibling Sweep, Contract dùng chung, PreparedEffect, _prepare_get_artifact(), _prepare_submit_episode(), _apply(), _apply_skill(), _prepare_work_task() (+36 more)

### Community 118 - "_drive"
Cohesion: 0.07
Nodes (21): _assert_no_ok_sample_with_foreign_span(), _Clock, _drive(), _foreign(), _full(), _Harness, _run_on(), test_r5_failed_response_never_yields_an_ok_sample_under_overlap() (+13 more)

### Community 119 - "_run_restore_store"
Cohesion: 0.38
Nodes (7): _adapters_for(), _mark(), _run_restore_store(), _run_serve_recover(), _on_ready(), _run_serve_recover_stop(), _on_ready()

### Community 120 - "OwnerLoop"
Cohesion: 0.13
Nodes (7): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal-P2 (P2): Oracle Cutoff Chung Cho Shutdown Daemon (`test_kernel_daemon.py:5223`), OwnerLoop, expire(), _unavailable_error()

### Community 121 - "test_t9_libproc_client_pid.py"
Cohesion: 0.15
Nodes (20): _client(), _fake_proc(), readlink(), _fdinfo(), _lookup(), _lsof(), _on(), _patch_libproc_cdll() (+12 more)

### Community 122 - "Path"
Cohesion: 0.06
Nodes (52): default_pytest_shards(), assert_refused_attempt(), budget_reason(), clean_environment(), cli_or_fail(), ClockRunner, gate_cli(), gate_run() (+44 more)

### Community 123 - "test_win32_job_object_lifecycle_and_non_win32_graceful_noop"
Cohesion: 0.06
Nodes (22): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W3 & Rereview P2 (P2): Oracle Kill Tiến Trình, Job Object & Process Group (`test_gate_receipt.py`), _kill_tree(), _ProcessCleanupError, run(), _win32_assign_job() (+14 more)

### Community 124 - "NativeHostReceipt"
Cohesion: 0.09
Nodes (24): 1.1 Phiên bản & bằng chứng quan sát được (read-only), 1.2 Ma trận trường quan sát O2/O9 theo từng loại dữ liệu (`unknown` / `unavailable` fail-closed), 1. Bảng nền host đã xác minh & Ma trận Capture O2/O9 (`Claude Code` & `Codex`), 3.1 Danh mục nhóm lệnh Authority bắt buộc cấu hình `ask` ở Lớp 2 (§11.3 & I3 plan), 3.2 Neo `NativeHostReceipt` & Quy tắc vô hiệu hóa kép, 3. Lớp 2 (§11.3), 11 nhóm lệnh Authority & Vô hiệu hóa `NativeHostReceipt`, 4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4), 4.2 Tách mốc rời `active` và mốc tạo checkpoint `in_progress_unknown` (`SP2-3`/`SP2-4`, §7.3–§7.4) (+16 more)

### Community 125 - "Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native"
Cohesion: 0.22
Nodes (9): 1. Phạm vi SP1 đợt 2 và phần chuyển giao, 2. Cơ chế pin source, khác biệt spec và provenance artifact, 3. Baseline Task 8 và ma trận Gate / OS của Task 9, 4. Verdict Q4 · Kết nối native theo từng host, 5. Đối chiếu §20, bảng crash và giới hạn phải giữ khi đóng, Baseline lịch sử tại pin Task 8 (`3527a99803059cb06b5120cd18edea2e1a828857`), Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native, Không thuộc SP1 đợt 2 (hoãn đúng theo D1–D8 và spec §20) (+1 more)

### Community 126 - "test_outbox_durability_and_limits.py"
Cohesion: 0.08
Nodes (30): _clean_env(), _mk_event(), _mk_gap(), test_ack_is_durable_and_unknown_sequences_are_safe(), test_enqueue_and_read_pending_are_detached_from_caller_mutation(), test_enqueue_rejects_non_record_objects(), test_enqueue_survives_immediate_os_exit_after_commit(), test_outbox_100mb_default_smaller_cap_enospc_and_space_reclaim() (+22 more)

### Community 127 - "PermissionGuard"
Cohesion: 0.08
Nodes (25): PermissionGuard, guard(), secured_file(), test_ancestor_with_only_add_file_for_users_is_accepted(), test_ancestor_with_takeover_right_for_users_is_reported(), test_everyone_ace_is_reported(), test_fake_clock_advances_and_sets(), test_fake_clock_refuses_naive_datetimes() (+17 more)

### Community 128 - "create_store_backup"
Cohesion: 0.03
Nodes (118): PlatformTraits, copy_blobs(), copy_database(), create_maintenance_backup(), create_policy_backup(), create_store_backup(), _data_version(), _fail() (+110 more)

### Community 129 - "FakeRunner"
Cohesion: 0.07
Nodes (20): _clean_env(), FakeRunner, run_with(), test_failed_preflight_is_not_accepted(), test_failed_uv_sync_is_not_accepted_and_worktree_is_removed(), test_failed_worktree_removal_is_reported_and_not_accepted(), test_junit_temp_file_is_removed(), test_phase_failure_is_not_accepted_and_worktree_is_removed() (+12 more)

### Community 130 - "open_test_loopback_transport"
Cohesion: 0.04
Nodes (58): Task 7 · CLI và MCP stdio shim, build_tool_caller(), main(), _parse_status_profile_arg(), read_status(), select_workspace(), _extract_mcp_tool_envelope(), _http_response() (+50 more)

### Community 131 - "test_i4_r6_job_payload_holder.py"
Cohesion: 0.15
Nodes (19): _ans(), _apply_mutation(), _assert_refused(), _health_tls(), _job_holds(), _job_state(), _lookup_names(), _mutate() (+11 more)

### Community 132 - "test_windows_r20_f1_f2_authority_and_sync_durability"
Cohesion: 0.06
Nodes (13): test_r54_rollback_post_rename_blocks_acl_and_perm_error_stays_resumable(), _fake_stat(), _flaky_acl(), _spy_acl(), _spy_mode(), test_windows_r20_f1_f2_authority_and_sync_durability(), _check_q25_after_pub(), _crash_apply_ir() (+5 more)

### Community 133 - "._check"
Cohesion: 0.06
Nodes (13): C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass, Behavioral Mutation Receipts (Bug-Proof Testing), Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification, Critical Findings, Minor #1 (`docs sync`) — Aligning SP3 Crash Matrix with SP1 `skill_activation_grants`, Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment, Minor Findings, SP3-6 Codex Round 2 Remediation — 3-Part Fix Notes & Mutation Receipts (+5 more)

### Community 134 - "_plant_squatter_hook"
Cohesion: 0.19
Nodes (12): _plant_squatter_hook(), _plant_once(), racing_mkdir(), racing_os_mkdir(), racing_rename(), racing_rename_dir(), racing_replace(), _same() (+4 more)

### Community 135 - "_ScandirStatEntryProxy"
Cohesion: 0.09
Nodes (6): _on_stat(), _wrapped(), _ScandirIterProxy, _ScandirStatEntryProxy, _SecureDirHookPermissions, _symlink_mode_stat()

### Community 136 - "test_remediation_c04_r2_cas_siblings.py"
Cohesion: 0.11
Nodes (29): complete_backups(), fresh_root(), held_blob_moved_behind_a_linked_shard(), hex_of(), make_directory_link(), outside_blob_behind_a_linked_shard(), outside_directory(), test_copy_blobs_refuses_a_blob_that_is_a_symlink() (+21 more)

### Community 137 - "_AdmittedOwnerSession"
Cohesion: 0.05
Nodes (5): _build(), _AdmittedOwnerSession, _claim_and_submit_job(), step_owner_work(), _render()

### Community 138 - "test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy"
Cohesion: 0.09
Nodes (28): parse_operator_body(), _arm_run_owner_spy(), _count_nonces(), _enroll_body(), _envelope(), _error_code(), _hold_owner(), _init_fixture() (+20 more)

### Community 139 - ".reconcile_skill_blocks"
Cohesion: 0.10
Nodes (23): 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit, 9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment, Isolated Behavioral Mutation Receipts (4 Mutants Killed & Restored), Observed Check & Test Receipts, SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts, Verification & Behavioral Mutation Receipts (Bug-Proof Testing), 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof, 1. Observed Original RED (Before Production Edits on Round 5 Bugs) (+15 more)

### Community 140 - "_doctor_storage_probes.py"
Cohesion: 0.12
Nodes (17): DoctorRetentionStats, DoctorStorageStats, file_digest(), HolderProjection, check_pair_projection_parity(), _check_projection_parity(), _check_sqlite_integrity(), _collect_cas_digests() (+9 more)

### Community 141 - "test_t8_review_w01_private_equivalence.py"
Cohesion: 0.11
Nodes (27): _blank(), _corpus(), _filtered(), _marker(), _new_phase(), _old(), _old_private(), _OldReject (+19 more)

### Community 142 - "_daemon_health.py"
Cohesion: 0.04
Nodes (36): F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7), parse_fix_request_body(), historical_codes(), _live_layer2_degraded(), _live_only(), prepare_deep_health(), render_deep_health(), _require_stored_health_result() (+28 more)

### Community 143 - "test_remediation_i2_t4a.py"
Cohesion: 0.15
Nodes (24): _auth_for(), _build_r02_plan(), _clone_closed_data_root(), _ctx_for(), _desc(), _expect_err(), _expect_ok(), FakeObserver (+16 more)

### Community 144 - "storage/skills.py"
Cohesion: 0.06
Nodes (35): C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths, I7 — Unguarded `SkillStore._read_conn()` inside active `KernelTx` write transactions, Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution, SkillScope, utc_timestamp(), read_delivered_skill_items_sql(), db_of(), decode_head_row() (+27 more)

### Community 145 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.13
Nodes (27): test_p01_r2_glob_edge_near_miss_stays_with_a_blocked_twin(), test_p01_r2_glob_edge_pattern_is_enforced_next_to_the_shipped_defaults(), test_p01_r2_glob_edge_pattern_is_enforced_under_every_wrapper_combination(), test_p01_r2_glob_edge_token_is_redacted_and_keeps_the_other_wrappers(), test_p01_r2_glob_edges_need_a_kept_wrapper_character(), _apply(), _check(), _components() (+19 more)

### Community 146 - "Super-brain2: thiết kế hệ thống tổng thể"
Cohesion: 0.02
Nodes (97): Câu hỏi cần chủ dự án quyết định, Ghi chú quy trình, Kết luận, Phát hiện, Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs), Fix Note · Re-review SP3-0 Vòng 3 (R3-01..R3-04), R3-02 · P1 · Ghim `recovery_grant` của `skill_activate` với `expected_restore_epoch`, R3-03 · P2 · Ca đối nghịch ghim bản lịch sử (`epoch=1`) khi head đã tiến (`epoch=2`) (+89 more)

### Community 147 - "test_t9_checkout_spelling.py"
Cohesion: 0.12
Nodes (13): _FakeFs, __init__(), inode(), _fold(), _install(), _Node, _spelling(), test_a_symlink_entry_is_never_chosen() (+5 more)

### Community 148 - "test_outbox_r8_migration_and_limits.py"
Cohesion: 0.11
Nodes (19): stream_dir_key(), _enqueue_hook(), _mk_event(), _record_digest(), _same_bucket_key(), _stream_dir(), test_r8_finding1_legacy_v1_v2_cursor_survives_gap_event_ack_and_backfills_digest(), test_r8_finding2_interrupted_migration_and_frame_reconcile_preserve_binding_count_cap() (+11 more)

### Community 150 - "PolicySkillMixin"
Cohesion: 0.09
Nodes (26): Important #4 (I6) — Deterministic Ordering on Restore Pin/Loss No-Op Comparison, 2. Critical #2 (Rejection Grant Fence) — Explicit `grant_action` Discriminator (`POLICY_V10`), apply_reconcile_skill_blocks_in_tx(), compute_snapshot_skill_coverage_digest(), PolicySkillMixin, apply_policy_v10(), apply_policy_v9(), carry_forward_skill_policy_from_live() (+18 more)

### Community 151 - "InstalledMcpPipeSession"
Cohesion: 0.04
Nodes (19): _handle(), test_t9_r05_win32_descendant_snapshot_pin_rejects_recycled_child_occupant(), test_t9_r05_win32_job_pids_cap_break_on_large_assigned_count(), test_t9_r05_win32_unpinned_ticks_never_terminates_or_waits_reopened_pid(), test_win32_descendant_pids_exited_root_open_handle_and_recycled_ppid_rejection(), _stop_tree(), inc2_child_env(), InstalledServeProcess (+11 more)

### Community 152 - "CaptureDoctorProbePort"
Cohesion: 0.09
Nodes (16): 1. Điểm vào, 3. Phạm vi và giới hạn, 4. Bằng chứng, Bàn giao I4 → SP2-5 · Năm mặt kiểm M1, run_external_fix_ports(), CaptureDoctorProbePort, OutboxReplayPort, SupervisorControlPort (+8 more)

### Community 153 - "test_remediation_c04_cas_shard_boundary.py"
Cohesion: 0.21
Nodes (18): attempt(), fresh_root(), make_directory_link(), make_readable_by_others(), outside_directory(), put_through_a_linked_new_shard(), read_through_a_linked_existing_shard(), same_shard_payload() (+10 more)

### Community 154 - "test_remediation_c08_r2_real_probe.py"
Cohesion: 0.13
Nodes (16): assert_ancestor_problem_is_a_reason(), fake_token_api(), windll(), FakeAdvapi32, _Function, independent_app_container_query(), insecure_parent(), problems() (+8 more)

### Community 155 - "_policy_mutations.py"
Cohesion: 0.16
Nodes (23): validate_policy_intent_payload(), build_policy_snapshot(), decode_stored_principal(), ensure_v2_tables(), _parse_policy_version(), policy_allows(), read_policy_request_digest_key(), read_policy_request_digest_key_by_id() (+15 more)

### Community 156 - "SignerRecord"
Cohesion: 0.06
Nodes (29): _check_approval_envelope(), _format_preview_payload(), challenge_from_issued(), diff_to_json(), parse_offline_approval(), verify_backup_signer_record_dr(), verify_ssh_proof(), outcome_to_json() (+21 more)

### Community 157 - "crash_cases.py"
Cohesion: 0.03
Nodes (135): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal2-P2b (P2): Tách Hai Nhánh Envelope Uncertain Theo Đặc Tả §6.5 (`crash_cases.py`, `sp1-crash-table.md`), _context(), test_attempt_three_dead_letters_after_claim_crash(), test_crash_before_commit_leaves_no_effect_and_one_retry_applies(), test_daemon_crash_preserves_store_and_fences_old_endpoint() (+127 more)

### Community 158 - "test_i4_r8_doctor_integrity_settle.py"
Cohesion: 0.12
Nodes (18): _blocked_report(), _break_blob(), _durable(), _err_code(), _fail_terminal_once(), append_record(), _poke_until(), _runs_for() (+10 more)

### Community 159 - "owner_entry.py"
Cohesion: 0.20
Nodes (13): register_maintenance_backend(), ensure_maintenance_backend(), _explicit_owner_adapters(), _is_abs_path(), main(), _OfflineRestoreArgs, _parse_owner_args(), _parse_restore_owner_args() (+5 more)

### Community 160 - "make_operator_executor"
Cohesion: 0.23
Nodes (8): _await_owner_future(), _check_live_budget(), execute(), _fix_on_owner(), _phase1(), _phase3(), _phase3_doctor(), slow()

### Community 161 - "init_entry.py"
Cohesion: 0.07
Nodes (37): _complete_init_under_runtime(), drop_stages(), persist(), sweep_prefix(), track_stage(), _resume_cli_credential(), _start_marked_init(), _check_premeta_policy() (+29 more)

### Community 162 - "AuthGate"
Cohesion: 0.07
Nodes (7): Đã hoàn thiện trong kernel SP1 đợt 2, AuthGate, evaluate_shallow_health(), AtomicRequestAuthState, ShallowHealthMeta, RequestAuthView, _seed_valid_view()

### Community 163 - "_doctor_fix.py"
Cohesion: 0.12
Nodes (12): _assert_expected_entry_type(), ensure_no_links_in_tree(), _is_link(), _resolve_pre_identity(), _scandir_below_root(), _verify_and_secure(), handle_transient(), classify_below_root_failure() (+4 more)

### Community 165 - "bootstrap_templates.py"
Cohesion: 0.10
Nodes (36): _adopt_legacy(), BootstrapPlan, BootstrapTargetPlan, build_capture_hook_command(), _capture_handler(), _check_chain_no_links(), _checkout_capture_paths(), codex_layer2_rules_text() (+28 more)

### Community 166 - "_posix_dev_ino_sim"
Cohesion: 0.05
Nodes (41): _clone_stat_with_dev_ino(), _is_within_exact_components(), _posix_dev_ino_sim(), _alloc_fd(), close(), __init__(), _lex_norm(), _sim_close() (+33 more)

### Community 167 - "WorkspaceBinding"
Cohesion: 0.06
Nodes (24): Kiểm tra lại bản sửa, Kết luận đối chiếu, Quy trình release, Từng finding và cách xử lý, Đối chiếu review ngoài · SP1 đợt 2, Kết quả kiểm tra lại và provenance, Scope và gate, Xử lý từng nhận xét (+16 more)

### Community 168 - "TransportHarness"
Cohesion: 0.07
Nodes (5): _capture_event_row(), _operator_call(), replies_done(), submit(), TransportHarness

### Community 169 - "fixture_daemon"
Cohesion: 0.11
Nodes (14): Task 8 · Fault injection và full gate, _binding_row(), _field_lineage(), _lineage_tables(), settle(), test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage(), frame(), test_snapshot_fallback_preserves_known_and_unknown_sources_through_rebuild() (+6 more)

### Community 170 - "_log_rotate.py"
Cohesion: 0.18
Nodes (14): _finish_shifting(), _is_link_stat(), _map_busy_or_io(), _open_gate(), _parse_state(), _publish_move(), _recover_interrupted_rotations(), _require_non_link() (+6 more)

### Community 171 - "test_bounded_worker.py"
Cohesion: 0.09
Nodes (33): _win32_process_creation_ticks(), _win32_wait_or_terminate_pid(), _assert_alive_then_end(), _bounded(), _bounded_failure(), open_session(), _open(), _pid_of() (+25 more)

### Community 172 - "InstalledMcpPipeSession"
Cohesion: 0.11
Nodes (3): test_owner_driver_revoked_stamp_error_logging_and_cutoff_cleanup(), _InstalledMcpCaller, InstalledMcpPipeSession

### Community 173 - "test_doctor_fix.py"
Cohesion: 0.03
Nodes (74): _assert_cli_error(), _assert_completed_fix_json(), _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _check_by(), _init_store_with_tls(), _init_via_installed_wheel() (+66 more)

### Community 174 - "LoopbackTarget"
Cohesion: 0.03
Nodes (48): B · T7a stdio độc lập, T7b nối daemon, connect(), _has_connection_close(), LoopbackClient, LoopbackTarget, LoopbackTransportError, PinnedConnection, _prepare_capture_request() (+40 more)

### Community 175 - "run_online_doctor_fix"
Cohesion: 0.10
Nodes (15): build_fix_response(), build_interrupted_fix_response(), execute_post_open_fixes(), FixInterrupted, make_action_outcome(), execute_fix(), _authorize(), _live_rt() (+7 more)

### Community 176 - "test_owner_driver_non_release_error_quiesced_and_timeout_logging"
Cohesion: 0.04
Nodes (34): 2. Sibling sweep, _arm_premove_io_error(), _probe_fail_premove(), _hold_lookup_before_reply(), _event_for(), _held_best_effort(), _held_release(), _tracked_lookup() (+26 more)

### Community 177 - "test_doctor_snapshot_groups_and_durability_tier"
Cohesion: 0.09
Nodes (21): _check_by(), _checks_in(), _deny_read_access(), _eacces(), _forbid_network(), _grant_wide_access(), _init_root(), _leave_uncheckpointed_runtime_wal() (+13 more)

### Community 178 - "Kế hoạch trích xuất Super-brain2"
Cohesion: 0.14
Nodes (13): 1. Nguồn và mục tiêu, 2. Vì sao không copy nguyên được (số đo trên `f83271d`), 3. Kiến trúc đích, 4. Hàng rào tự động (Giai đoạn 0, làm trước khi chuyển code), 5. Phạm vi và thứ tự chuyển, 6. Quy trình chuyển một module, 7. Quyết định cần chủ dự án chốt, 8. Rủi ro (+5 more)

### Community 179 - "test_i4_a1_a2_job_lifecycle.py"
Cohesion: 0.03
Nodes (70): find_active_doctor_job(), StorageDoctorReader, _assert_backward_jump_defers_schedule(), _assert_clean_stop(), _assert_periodic_schedule_settled(), _attach_owner_wait_spy(), _complete_direct_startup(), _count_claimed_reconciles() (+62 more)

### Community 180 - "_Run"
Cohesion: 0.11
Nodes (5): _entropy(), _sensitive_key(), _is_structural_id(), _Run, _TextScans

### Community 181 - "IdGenerator"
Cohesion: 0.38
Nodes (7): id_timestamp_ms(), IdGenerator, test_clock_rollback_keeps_ids_increasing(), test_counter_overflow_borrows_a_millisecond(), test_id_timestamp_ms_reads_the_embedded_timestamp(), test_ids_are_v7_and_strictly_increasing_across_4096_in_one_ms(), test_ids_from_threads_are_unique()

### Community 182 - "review_web_entry.py"
Cohesion: 0.03
Nodes (29): ReviewSession, open_review_web_server(), _esc(), render_review_html(), _extract_session_cookie(), _HttpReject, ReviewWebServer, _security_headers() (+21 more)

### Community 183 - "test_i2_close_01_transport_stdio.py"
Cohesion: 0.12
Nodes (17): _envelope_at_bytes(), _expect_error_code(), _expect_ok_prepare(), _fill_pad_to_bytes(), _mcp_result_at_bytes(), render_frame(), _NearCapResponseDomain, _pre_r41_hmac() (+9 more)

### Community 184 - "inc3_crash_cases.py"
Cohesion: 0.10
Nodes (40): _context(), test_apply_journal_crash_matrix(), test_case_107_corrupt_backup_halts_rollback_recovery_required(), test_interrupted_rollback_resume_after_crash_through_wheel(), test_matrix_detects_omitted_i33_crashpoint(), test_positive_control_apply_succeeds_without_fault_env(), test_reset_signers_between_crash_and_restart_marks_recovery_required(), _write_json() (+32 more)

### Community 185 - "Path"
Cohesion: 0.13
Nodes (13): _f3_request(), _fail_marker_write(), boom(), test_f3_completed_and_user_owned_stores_refuse_init_without_mutation(), test_f3_foreign_byte1_stage_file_never_deleted_by_other_init(), test_f3_foreign_path_injected_into_durable_staging_files_fails_closed(), test_f3_hard_kill_after_first_byte_never_leaves_partial_final_name_and_retry_completes(), test_f3_interruption_before_marker_then_mid_resume_then_third_attempt_completes() (+5 more)

### Community 186 - "Path"
Cohesion: 0.15
Nodes (5): _BasePublisher, map_os_error(), _onedrive_reasons(), _rename_noreplace(), DurabilityReport

### Community 187 - "test_imports.py"
Cohesion: 0.16
Nodes (19): Task 1: Scaffold dự án và hàng rào kiến trúc, _edges(), files_over(), find_fault_hooks(), find_package_cycles(), visit(), find_violations(), _imports() (+11 more)

### Community 190 - "test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"
Cohesion: 0.04
Nodes (65): 1. R10-01 · P2 (I10) — Anchor Legacy Markdown Recovery on Known `title` (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 2. R10-02 · P2 (R9-03) — Case A Full Quarantined Subtree, Junction Classification, Broken Symlink & Isolated Nested-Lock Oracles (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits), 3.2 Final GREEN & Static Checks (strictly after final edit `_kernel_skills.py` & restorations), 3.3 4 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically on its target assertion, restored & re-verified PASS), 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, SP3-6 Codex Round 10 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 1. R11-01 · P2 (I10) — Evaluate All Candidates Before `expected_title` Anchoring in `extract_sections_strict` (`_kernel_skills.py`) (+57 more)

### Community 191 - "collect"
Cohesion: 0.12
Nodes (4): collect(), EnvironmentProbe, OsEnvironmentProbe, PathFacts

### Community 192 - "OwnerReply"
Cohesion: 0.16
Nodes (5): DeferredCallbackFuture, _error_reply_future(), submit_reply(), _resolved_reply_future(), OwnerReply

### Community 193 - "_NonOwnerParentPermissions"
Cohesion: 0.14
Nodes (5): _make_dir_link(), _NonOwnerParentPermissions, stat_physical_identity(), test_r03_win_stat_physical_reads_link_attrs_from_opened_handle(), _toctou_create()

### Community 194 - "_verified_store"
Cohesion: 0.12
Nodes (17): _loop(), _RecordingDoctor, test_a_host_version_change_after_the_latest_doctor_run_shows_in_deep_health(), test_a_layer2_config_change_after_the_latest_doctor_run_shows_in_deep_health(), test_a_replayed_sp2_era_health_result_is_rendered_by_the_doctor_renderer(), test_live_codes_are_dropped_from_a_doctor_runs_history(), test_a_failed_apply_on_the_approval_path_is_retried_by_the_next_check_on_any_path(), _busy_once() (+9 more)

### Community 195 - "Path"
Cohesion: 0.05
Nodes (21): LockFactory, LockHandle, LockProbePort, _assert_cli_error(), _assert_completed_doctor_json(), _assert_human_doctor_text(), _init_via_installed_wheel(), _ReadOnlyPublisherProxy (+13 more)

### Community 196 - "test_i2_close_01_canonical_compat.py"
Cohesion: 0.13
Nodes (19): _assert_backup_rejected(), _assert_manifest_raw_u007f(), _Choice, _DictSub, _FloatSub, _ListSub, _pre_r41_json(), _rewrite_manifest_pre_r41() (+11 more)

### Community 197 - "test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths"
Cohesion: 0.09
Nodes (8): _daemon(), _bg(), _on_ready(), _make_dir_link(), test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths(), __init__(), object_problems(), __init__()

### Community 198 - "measure"
Cohesion: 0.06
Nodes (24): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V1 (P1): Cache Wheel Session-Scoped & Khóa Nội Dung, Global Constraints, Kỹ thuật được phép (chọn theo từng file), _daemon(), measure() (+16 more)

### Community 199 - "early_policy_backup"
Cohesion: 0.21
Nodes (16): assert_refused_without_replacement(), early_policy_backup(), lose_brain_db(), marker(), publish_with_a_ledger_only_entry(), restore(), store_db_files(), test_a_crashed_policy_restore_keeps_the_signal() (+8 more)

### Community 200 - "doctor_probes_sp2.py"
Cohesion: 0.09
Nodes (27): 2. Năm mặt kiểm, host_platform(), DoctorReport, build_sp2_capture_probe(), _classify_provenance(), _eval_bootstrap_drift(), _eval_capture(), _eval_deep_health() (+19 more)

### Community 201 - "_skill_delivery_store.py"
Cohesion: 0.15
Nodes (11): 7. Important #5 (I10) — Lossless Partial `skill_patch` via `sections_json`, has_unresolved_pin_loss_sql(), list_active_candidates_sql(), list_pins_for_repo_sql(), read_skill_delivery_item_sql(), read_skill_get_result_sql(), record_skill_delivery_tx(), SkillDeliveryHeaderRow (+3 more)

### Community 203 - "test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations"
Cohesion: 0.09
Nodes (5): test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations(), _crash_end(), _pause_once(), _run_with_exec_reject_lstat(), _lstat_exec_reject_eio()

### Community 204 - "test_t9_ci_checkout_bytes.py"
Cohesion: 0.12
Nodes (10): ci_jobs(), ci_matrix_list(), ci_steps(), test_ci_runs_the_locked_gate_with_evidence_and_uploads_it_always(), test_ci_three_jobs_workflow_contract(), _job_git_environment(), test_ci_checkout_steps_require_full_history_fetch_depth_zero(), test_ci_forbids_pwsh_and_mandates_bash_for_test_execution_steps() (+2 more)

### Community 205 - "test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order"
Cohesion: 0.24
Nodes (10): _Case, test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order(), _at(), _before_endpoint_publish(), _finish(), _on_ready(), _owner_stop(), _quiesce() (+2 more)

### Community 206 - "_doctor_reader.py"
Cohesion: 0.06
Nodes (33): describe_exception(), DoctorAccountingLock, DoctorBootstrapDrift, DoctorDaemonStats, DoctorIdentityStats, DoctorJevStats, DoctorJournalInfo, DoctorPendingTombstones (+25 more)

### Community 207 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.10
Nodes (23): _both_paths(), _expand_class(), _filtered(), _fixed_token_failures(), fixed_token_samples(), _key_value_cases(), key_value_names(), test_r2_added_fixed_token_shape_is_redacted() (+15 more)

### Community 208 - "SkillCandidateRow"
Cohesion: 0.09
Nodes (4): SkillSource, SkillStatus, SkillCandidateRow, test_o5_local_selector_corpus_accuracy_budget_and_latency()

### Community 209 - "test_kinds.py"
Cohesion: 0.21
Nodes (18): validate_envelope(), invalid(), test_actor_outside_pattern_is_rejected(), test_core_kinds_match_the_brief(), test_entry_kind_definition_must_be_consistent(), test_free_text_payload_is_rejected_by_schema(), test_int_accepts_the_signed_64_bit_range(), test_int_outside_the_signed_64_bit_range_is_rejected() (+10 more)

### Community 210 - "test_cli_review_continue_and_operator_proposal_continue"
Cohesion: 0.20
Nodes (14): _create_md_proposal(), Ctx, _now_utc_fn(), _open_ctx(), _run_reconcile(), _seed_partial_apply(), _fail_second(), _sign() (+6 more)

### Community 211 - "test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks"
Cohesion: 0.08
Nodes (5): test_raising_future_callbacks_log_static_code_without_leaking_exception_text_or_traceback(), test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks(), _hold_owner_c(), _on_ready_c(), _run_serve_c()

### Community 212 - "_hook_adapter_bridge.py"
Cohesion: 0.15
Nodes (13): _json_loads_mapping(), AdapterCaptureStatus, strip_forbidden_client_keys(), adapt_native_hook_payload(), _compute_dedup_key(), _extract_native_payload(), _extract_raw_session_id(), prepare_native_hook() (+5 more)

### Community 213 - "assert_not_stored_policy_not_holder_ack_pair"
Cohesion: 0.32
Nodes (5): evaluate_takeover_edit_gate(), HandoffTakeoverEditDecision, test_takeover_edit_gate_scopes_not_stored_policy_to_open_handoff_takeover(), gate(), gate()

### Community 214 - "test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification"
Cohesion: 0.14
Nodes (4): test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification(), _is_endpoint_target(), publish(), write_new()

### Community 215 - ".rebuild_projections"
Cohesion: 0.14
Nodes (10): iter_entries(), live_prefix(), read_entries(), rebuild_prefix(), _create_tables(), _objects(), _quote(), _replay() (+2 more)

### Community 217 - ".get_proposal"
Cohesion: 0.29
Nodes (3): _as_int(), _corrupt(), _holder_uuid()

### Community 219 - "Scope"
Cohesion: 0.02
Nodes (78): 3.6 Đặc tả Schema Wire Canonical `mcp-tools-v2.json` cho SP3-1 (`proposed_pending_review`), Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện, Finding A — Task Scope Resolution on C5 ReadAck (`record_projected_read_acks`), R4-02 · P2 · Server chọn contract `ReadAck` theo `attempt.artifact_kind` đã lưu, I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking, M2 — `ReadAckInput` rejects explicit JSON `"artifact_kind": null` inconsistency, Important #6 (I8) — Historical Handoff `ReadAck` Replay with `artifact_kind="handoff"`, 5. Important #3 (I8) — Mixed Handoff & Skill `read_acks` Batch Replay (+70 more)

### Community 220 - "doctor_probes_sp2_store.py"
Cohesion: 0.08
Nodes (20): Implemented Modules (All New/Changed `src/` Files `<= 600` Lines), _trace_lookup(), _candidate_checkouts(), probe_sp2_layer2_readonly(), probe_sp2_store_readonly(), run_sp2_doctor_probes(), Sp2GapStatus, Sp2Layer2HarnessProbe (+12 more)

### Community 221 - "Path"
Cohesion: 0.19
Nodes (3): CrashProbePublisher, FaultyPublisher, _Passthrough

### Community 222 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 223 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 224 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 225 - "test_stop_before_ready_does_not_depend_on_background_event_conversion"
Cohesion: 0.22
Nodes (5): fail_second_start(), test_stop_before_ready_does_not_depend_on_background_event_conversion(), before_publish(), fire(), start()

### Community 226 - "test_metadata_writes_on_a_full_disk_are_storage_full"
Cohesion: 0.32
Nodes (4): _enospc(), test_directory_sync_on_a_full_disk_is_storage_full(), test_metadata_writes_on_a_full_disk_are_storage_full(), _full_for()

### Community 227 - "with"
Cohesion: 0.27
Nodes (17): steps, steps, steps, steps, steps, continue-on-error, if, name (+9 more)

### Community 228 - "test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards"
Cohesion: 0.13
Nodes (3): _dummy_profile(), test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards(), object_problems()

### Community 229 - "run_fixture_rehearsal"
Cohesion: 0.12
Nodes (10): run_fixture_rehearsal(), _write_bootstrap(), AuthorityCommandProbeResult, _build_receipt(), _build_receipt(), _grant_capture_producer(), test_codex_bootstrap_proposes_checkout_scoped_authority_prompt_rules(), test_codex_rule_drift_invalidates_policy_and_readonly_doctor() (+2 more)

### Community 230 - "storage/workspaces.py"
Cohesion: 0.03
Nodes (35): IdempotencyRow, parse_canonical_utc(), ArtifactReadAck, ArtifactSendAttempt, decode_resource_digests_json(), SendAttemptCompletion, MirrorCandidate, _default_is_expired() (+27 more)

### Community 231 - "test_t8_closure_wire.py"
Cohesion: 0.22
Nodes (15): _accepted(), _at_size(), _body_len(), _command(), _nested(), _refused(), test_c03_array_length_boundary(), test_c03_body_exactly_at_size_cap_is_accepted() (+7 more)

### Community 232 - "_drive"
Cohesion: 0.11
Nodes (10): child(), filtered(), observe(), _positive(), _belongs(), _Clock, _drive(), _Scenario (+2 more)

### Community 233 - "test_win32_failed_child_setup_releases_owned_resources"
Cohesion: 0.21
Nodes (6): popen(), test_win32_failed_child_setup_releases_owned_resources(), capture_child(), remember_job(), test_win32_second_pump_start_failure_rolls_back_child(), capture_child()

### Community 234 - "Trace"
Cohesion: 0.15
Nodes (8): error_code(), main(), pin(), Trace, exchange(), hooks(), reserved(), response()

### Community 235 - "RecipientProfile"
Cohesion: 0.09
Nodes (19): 2.1 Danh tính phiên gắn kép hai kho (`session_ref`), 2.2 Hồ sơ người nhận theo đoạn phiên (`SessionSegment`), 2.3 Phân loại `ExposureEvidence` trên từng `Event` / item (§7.2, §8.10), 2. Hồ sơ người nhận theo `SessionSegment` & Bằng chứng tiếp xúc `ExposureEvidence` (§7.2, §8.10), 11-Lens Self-Audit, classify_exposure_evidence(), _invalid(), should_open_new_segment() (+11 more)

### Community 236 - "_continuity_schema.py"
Cohesion: 0.14
Nodes (16): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 2 (P1) — `prepare_task` Privacy Filtering on `description` Before Goal Blob Staging, Finding 3 (P2) — Strict DDL Contract Verification in Store v8 Migration (`_handoff_schema.py`), SP2-4 Review Fix Note (`cbd9bf7` → Remediation Round 1), apply_capture_store_v6() (+8 more)

### Community 238 - "PhysicalObjectId"
Cohesion: 0.03
Nodes (63): ApplyJournal và recovery_grant (SP1 đợt 3, I3-3), Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`), _append_thread_lock(), atomic_append_no_follow(), _ByHandleFileInfo, _ensure_trusted_dir(), _FileIdInfo, _Filetime (+55 more)

### Community 239 - "test_i4_r7_remediation.py"
Cohesion: 0.12
Nodes (18): _verified_ssh_scratch_dir(), _ensure_scratch_base(), _adapters_with_scratch_base(), _adapters_with_secure_hook(), _grant_inheritable_admin_ace(), _make_wide_dir(), test_r7_ensure_scratch_base_concurrent_barrier_race(), _worker() (+10 more)

### Community 240 - "gate-windows-worker"
Cohesion: 0.17
Nodes (15): strategy, strategy, strategy, strategy, if, name, runs-on, strategy (+7 more)

### Community 241 - "SkillRestoreStageHook"
Cohesion: 0.09
Nodes (20): C2 — Marking superseded heads `dormant` breaks pinned historical revisions, I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions, I4 — DR reconciliation (`reconcile_skill_blocks`) & restore (`SkillRestoreStageHook`) missing identity, epoch, resource-quarantine, and corrupt-live-DB handling, Important Findings, M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note, M4 — Strengthened SP3 verification & schema oracles (Lens #10), Minor Findings, Re-Audit Important #1 — Stale `(11, 8)` / capability expectations & real restore/privacy regressions uncovered by full suite (+12 more)

### Community 242 - "test_t8_closure_privacy_r5_shapes.py"
Cohesion: 0.38
Nodes (10): _filtered(), _kv_with(), _patch(), test_r5_added_fixed_shape_is_applied_to_every_match(), test_r5_added_key_value_alternative_shape_is_applied(), test_r5_positive_control_unpatched_text_without_a_match_is_kept(), test_r5_wider_shipped_auth_header_rule_redacts_new_matches(), test_r5_wider_shipped_auth_scheme_rule_redacts_new_matches() (+2 more)

### Community 243 - "test_r32_01_parent_acl_check_handle_pinned_blocks_aba_and_initial_absent_and_unpinned"
Cohesion: 0.10
Nodes (4): test_r32_01_parent_acl_check_handle_pinned_blocks_aba_and_initial_absent_and_unpinned(), _make_obj_insecure(), _make_takeover_insecure(), _make_unpinned_os()

### Community 244 - "PolicySessionMixin"
Cohesion: 0.16
Nodes (3): SessionBindingRecord, _decode_binding(), PolicySessionMixin

### Community 245 - "Connection"
Cohesion: 0.08
Nodes (20): _policy_v10(), _policy_v2(), _policy_v3(), _policy_v5(), _policy_v6(), _policy_v7(), _policy_v8(), _policy_v9() (+12 more)

### Community 246 - "init_store"
Cohesion: 0.16
Nodes (10): init_store(), InitRequest, _preflight_base_paths(), test_f3_init_store_durable_recovery_across_tls_daemon_and_credential_failures(), test_f3_init_store_negative_guards_do_not_mutate_existing_bytes(), assert_foreign_byte1_stage_preserved(), assert_init_preserves_files(), crash_init_after_first_byte() (+2 more)

### Community 247 - "durable.py"
Cohesion: 0.24
Nodes (12): _components(), _detect_darwin(), detect_fs(), _detect_linux(), _detect_windows(), _existing_ancestor(), _fs_from_mountinfo(), _unescape_mountinfo() (+4 more)

### Community 248 - "os/workspaces.py"
Cohesion: 0.13
Nodes (18): build_registration(), canonical_remote_locator(), _file_locator(), _fold(), _host_port(), _invalid(), _is_absolute(), _is_within_checkout() (+10 more)

### Community 249 - "_run_main"
Cohesion: 0.22
Nodes (9): _event_stdin(), _run_main(), _fake_exit(), _gaps(), _StallingSpool, test_a_slow_diagnostic_log_cannot_spend_the_capture_gap_reserve(), test_stalled_outbox_write_leaves_a_durable_capture_gap_before_the_hook_ends(), test_the_hard_cap_counts_from_process_entry() (+1 more)

### Community 250 - "PermissionProblem"
Cohesion: 0.15
Nodes (5): _collect_problems(), inspect_entry(), PermissionProblem, object_problems(), _PermissionSpy

### Community 251 - "_init_doctor_root"
Cohesion: 0.05
Nodes (28): _init_doctor_root(), _ro_db(), _running_owner_loop(), _submit_tool(), test_90d_ttl_and_24h_debounced_gc_removes_doctor_run_and_idempotency_preserving_job_descriptor(), test_get_health_deep_quarantined_descriptor_and_blob_fail_closed_on_replay(), test_online_restore_fences_inflight_and_queued_prerestore_doctor_runs(), _assert_no_stale_marker_in_store() (+20 more)

### Community 252 - "RealPytestRunner"
Cohesion: 0.26
Nodes (5): RealPytestRunner, reasons_naming(), run_gate_on(), test_a_run_with_a_non_strict_xpass_is_not_accepted(), test_passes_and_expected_failures_are_still_classified_as_such()

### Community 253 - "test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator"
Cohesion: 0.12
Nodes (6): test_r22_03_select_staging_dir_zero_side_effects_on_wrong_volume(), _spy_mkdir(), test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator(), _spy_fstat(), _spy_win_id(), _trigger_swap()

### Community 254 - "core/errors.py"
Cohesion: 0.03
Nodes (49): sync_directory_strict(), _find_in_abs_dirs(), _lock(), _OsOutboxFileLock, _unlock(), _fast_abs_str(), is_link(), _is_link() (+41 more)

### Community 255 - "PolicyView"
Cohesion: 0.04
Nodes (16): Task 9: CAS có holder, D1. Khởi động theo nhu cầu từ phiên owner, D2. Định danh daemon trước khi gửi bí mật, D3. Principal, quyền và bootstrap giữa hai đợt, D4. Side effect và replay, D5. Deadline, hàng đợi và recovery, D6. Privacy và lineage trước khi mở đường ghi, D7. Phạm vi công bố tool và nghiệm thu (+8 more)

### Community 257 - "_patch_fake_linux_holders"
Cohesion: 0.20
Nodes (9): _make_fake_proc(), test_linux_lookup_retries_briefly_while_live_and_stops_on_close(), test_linux_proc_checks_own_pid_before_newer_pids_and_keeps_early_sighting(), fake_readlink(), test_linux_proc_closes_before_sighting_is_rejected(), test_linux_proc_explicit_proc_root_scans_descending_without_self_shortcut(), test_linux_proc_mru_recent_clients_and_nearby_pid_ordering(), test_linux_proc_multi_holder_still_rejects_after_checking_own_pid() (+1 more)

### Community 258 - "test_t8_closure_privacy_r4_literals.py"
Cohesion: 0.35
Nodes (7): _filtered(), optional_literal_shape(), test_r4_added_key_value_alternative_ending_in_escape_then_literal_is_redacted(), test_r4_added_shape_with_optional_literal_redacts_both_spellings(), test_r4_escape_alternative_near_misses_are_kept(), test_r4_optional_literal_shape_near_misses_are_kept(), _with_alternative()

### Community 260 - "ast"
Cohesion: 0.25
Nodes (11): make_package(), find_os_boundary_violations(), _is_forbidden_module(), _is_os_adapter_path(), OsBoundaryViolation, _scan_file(), test_no_os_branching_outside_os_adapters(), test_scanner_allows_os_adapters_and_non_platform_stdlib_uses() (+3 more)

### Community 261 - "host_version.py"
Cohesion: 0.20
Nodes (7): _parse_version_line(), probe_installed_host_version(), probe_observed_host_versions(), find_host_executable(), _is_link_or_non_regular(), probe_windows_codex_appx_version(), run_host_version_command()

### Community 262 - "WindowsPublisher"
Cohesion: 0.15
Nodes (11): Task 5: `durable_publish` và mức độ bền, DarwinPublisher, _is_disk_full(), _move_file_ex(), PosixPublisher, publisher_for(), WindowsPublisher, _winerror() (+3 more)

### Community 263 - "Super-brain2 Parallel Development Implementation Plan"
Cohesion: 0.17
Nodes (12): A · Tiếp tục và đóng Task 6b, C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim, Global Constraints, Ngân sách full gate, Phân công có thể bắt đầu song song, Phần có thể làm song song sau SP1 đợt 2, Quy tắc tích hợp, Quyết định ngày 01/12/2026 cho các mốc nội bộ trên Windows (+4 more)

### Community 264 - "CaptureBatchCommand"
Cohesion: 0.04
Nodes (55): CaptureClient, drain_outbox(), CaptureBatchCommand, _ev_dict(), _get_health(), _iso(), _owner(), _publish_auth_overlay() (+47 more)

### Community 265 - "steps"
Cohesion: 0.26
Nodes (12): EVENT_BASE, EVENT_NAME, steps, steps, env, id, if, name (+4 more)

### Community 266 - "Intent"
Cohesion: 0.17
Nodes (3): _revoke_active_cli_credentials(), BootstrapAuthorization, Intent

### Community 267 - "3. Đề xuất khóa quyết định §19 (SP3-0 mục 5)"
Cohesion: 0.13
Nodes (15): 1.1 Bản đặc tả đã tham chiếu, 1.2 Ghim các nhánh & SHA tham chiếu, 1.4 Đầu mối phối hợp file dùng chung (sau khi ghim baseline SP2), 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6), 2.1 Định nghĩa vận hành trước khi đo, 2.2 Ba thí nghiệm O11 (trạng thái thực thi: `not_run`), 2. Giao thức thực nghiệm O11 và trạng thái hiện tại (SP3-0 mục 1–4), 3.1 Giới hạn kích thước UTF-8 và cấu trúc skill (`proposed_pending_review`) (+7 more)

### Community 268 - "_wire_catalog.py"
Cohesion: 0.08
Nodes (26): Task 1 · Schema canonical, codec và catalog, WorkspaceProfile, ToolCatalog, ToolSpec, build_catalog(), _build_defs_closure(), _clone_catalog(), _collect_local_def_refs() (+18 more)

### Community 269 - "test_a_retry_in_a_new_process_syncs_cas_before_the_ref"
Cohesion: 0.28
Nodes (7): FailingParentSync, held(), store(), test_a_retry_in_a_new_process_syncs_cas_before_the_ref(), observed(), test_a_retry_whose_cas_resync_fails_again_fails_and_records_no_ref(), test_the_put_after_a_failed_resync_syncs_cas_again()

### Community 270 - "json"
Cohesion: 0.02
Nodes (63): _json_bytes(), _decode(), _Slot, test_an_unavailable_drive_is_promptly_refused(), UnforeseenPreflightError, test_ci_seal_helper_rejects_changed_input_and_changed_manifest(), test_installed_wheel_env_excludes_dev_dependencies_and_editable_pth(), read_pause_marker() (+55 more)

### Community 271 - "gate-macos-aggregate"
Cohesion: 0.18
Nodes (10): env, T9_TEST_SEAL_R19_SHA256, if, name, needs, runs-on, timeout-minutes, jobs (+2 more)

### Community 272 - "_init"
Cohesion: 0.22
Nodes (10): _init(), _signer_reset_rows(), _ssh_enrollment(), test_brain_init_bootstraps_store_tls_cli_principal_and_tofu_signer(), test_brain_init_refuses_an_existing_store_without_touching_bytes(), test_brain_init_routes_to_the_isolated_init_entry(), test_cli_subprocess_on_posix_keeps_execv_replacement_semantics(), test_main_with_explicit_argv_never_replaces_the_calling_process() (+2 more)

### Community 273 - "test_t8_review_w02_canonical_payload_source.py"
Cohesion: 0.26
Nodes (7): _ctx_names(), _name(), test_w02_checker_accepts_the_owner_shape(), test_w02_checker_refuses_breaches(), test_w02_only_the_owner_path_sets_canonical_payload_from_verified_bytes(), _tree(), violations()

### Community 274 - "_tls_identity.py"
Cohesion: 0.26
Nodes (7): ExpectedDaemonIdentity, _fallback_from_policy(), _load_server_cert(), _mismatch(), resolve_expected_identity(), _same_endpoint(), verify_profile_tls_identity()

### Community 275 - "test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap"
Cohesion: 0.20
Nodes (8): fallback_gap_id(), _commit(), _event(), _gap(), _stored_gap(), test_other_gap_mismatches_at_a_committed_slot_stay_conflicts(), test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap(), test_upgrade_replays_a_slot_derived_gap_onto_an_acked_legacy_gap()

### Community 276 - "Phát hiện"
Cohesion: 0.20
Nodes (10): Báo cáo review độc lập SP3-0, F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7, F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống, F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất, F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Phát hiện (+2 more)

### Community 277 - "Phát hiện cần xử lý"
Cohesion: 0.20
Nodes (10): Báo cáo re-review độc lập SP3-0 · Vòng 2, Kết quả đối chiếu F1–F6, Phát hiện cần xử lý, Phạm vi, R2-01 · P1 · Restore cả hai kho thiếu quy tắc thu hồi skill không hết hạn, R2-02 · P2 · Quy tắc từ chối epoch cũ loại cả revision còn trong snapshot, R2-03 · P2 · Fixture O5 buộc đề cử lesson chưa active, R2-04 · P1 · Đường khôi phục activation bỏ ngỏ kiểm quyền hiện hành (+2 more)

### Community 279 - "worker"
Cohesion: 0.33
Nodes (9): worker(), close(), commit(), connect(), execute(), rollback(), span(), wrap() (+1 more)

### Community 281 - "test_windows_r19_f4_int_rb_hold_and_f5_delete_only_cross_volume"
Cohesion: 0.18
Nodes (8): test_windows_r19_f4_int_rb_hold_and_f5_delete_only_cross_volume(), _crash_after_entry0_done(), _crash_after_hold(), _crash_pub_i(), _exdev_pub_nr(), _exdev_publish(), _fake_same_vol(), _is_vol_b()

### Community 282 - "main.py"
Cohesion: 0.14
Nodes (16): _is_valid_abs_path(), _is_valid_wait_ms(), main(), _parse_bootstrap_args(), _parse_cli_args(), _parse_doctor_args(), _parse_restore_args(), _parse_review_args() (+8 more)

### Community 283 - "OsAdapters"
Cohesion: 0.03
Nodes (103): Bảng đo T01–T25 + file đã sửa (`diag-remediate-v11/py3.14` & `py3.11`, tổng thời gian `testcase` theo file), Task 2 · Schema, principal và policy authority, Task 6 · Daemon và loopback admission, Ghi chú và tiêu chí riêng theo nhóm, Task 2: Tối ưu từng file theo bảng mục tiêu, _run_init(), kernel_store_extensions(), migrate_offline() (+95 more)

### Community 284 - "threading"
Cohesion: 0.03
Nodes (41): verify_server_tls_files(), OperatorHandle, sweep_legacy_continuity_copies(), collect_deferred_callbacks(), noop_thunk(), settle_and_submit_callbacks(), _check_tls_utc_window(), _open_owner_session() (+33 more)

### Community 285 - "FakeMonotonicClock"
Cohesion: 0.19
Nodes (3): FakeMonotonicClock, _wrap_normalize(), _wrap_timed()

### Community 286 - "portability"
Cohesion: 0.22
Nodes (8): jobs, portability, name, permissions, contents, if, needs, runs-on

### Community 287 - "test_t8_closure_privacy_r3_casefold.py"
Cohesion: 0.29
Nodes (5): added_shape(), _filtered(), test_r3_added_case_insensitive_fixed_shape_is_redacted_on_both_branches(), test_r3_added_case_insensitive_shape_near_misses_are_kept(), test_r3_existing_case_insensitive_key_value_rule_matches_folded_spelling()

### Community 289 - "test_t8_closure_prequeue.py"
Cohesion: 0.27
Nodes (7): _canonical(), _content(), _non_canonical_variants(), _produced(), test_c02_non_canonical_encoding_of_same_content_is_integrity_failure(), test_c02_positive_control_real_producer_payload_reconstructs(), test_c02_tool_or_scope_disagreeing_with_payload_is_integrity_failure()

### Community 290 - "test_any_exception_from_the_real_probe_is_a_reason"
Cohesion: 0.29
Nodes (5): assert_refused_naming(), run_gate_green(), test_any_exception_from_collect_environment_is_a_reason(), broken(), test_any_exception_from_the_real_probe_is_a_reason()

### Community 291 - "Any"
Cohesion: 0.18
Nodes (4): _BrokenStdout, _EgressPolicy, _eligible(), _NoRestriction

### Community 292 - "Phát hiện"
Cohesion: 0.25
Nodes (8): Báo cáo re-review độc lập SP3-0 vòng 3, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 2, R3-01 · P1 · Restore khi mất policy sống chưa bảo toàn thu hồi skill, R3-02 · P1 · Restore kho chính có thể tái áp activation từ grant của đời kho cũ, R3-03 · P2 · Ca full ref đang ghim đúng bản head nên bỏ lọt lỗi, R3-04 · P2 · Contract ReadAck skill chưa chốt digest bắt buộc

### Community 293 - "test_windows_missing_root_and_acl_probe_error_fail_closed_across_direct_and_ended_grant_recovery"
Cohesion: 0.18
Nodes (11): _interrupt_second(), test_windows_missing_root_and_acl_probe_error_fail_closed_across_direct_and_ended_grant_recovery(), _crash_after_tgt_restored(), _crash_on_rb_p(), _crash_on_second_mode(), _interrupt_second(), _interrupt_third(), _issue_apply_msg() (+3 more)

### Community 294 - "GIT_CONFIG_COUNT"
Cohesion: 0.54
Nodes (8): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, env, env, env, env, env

### Community 296 - "assert_unowned_stage_named_case_preserved"
Cohesion: 0.20
Nodes (6): test_f3_foreign_marker_and_stage_siblings_refused_without_mutation(), assert_foreign_marker_and_stages_refused(), assert_unowned_stage_named_case_preserved(), faulty_os(), marker_stage_name(), _secure_user_file()

### Community 297 - "Runbook · `brain doctor`"
Cohesion: 0.22
Nodes (8): 1. Chế độ chạy, 2. Đọc báo cáo, 3. Thao tác sửa an toàn, 4. Chạy nền, 5. Xử lý sự cố, 6. Bằng chứng nghiệm thu, Mẫu output đã lọc (`brain doctor --config <ABS> --json`), Runbook · `brain doctor`

### Community 298 - "Bàn giao SP1 đợt 1: nền tảng storage"
Cohesion: 0.29
Nodes (7): Bàn giao SP1 đợt 1: nền tảng storage, Bảng crash và các tình huống storage, Bằng chứng và tiếp tục, C01–C08 sau remediation, Các giới hạn phải giữ khi đóng, Môi trường và receipt, Phạm vi

### Community 299 - "_config"
Cohesion: 0.28
Nodes (5): _config(), _Fixture, _query(), _sqlite_cells_with(), _write_continuity_rows()

### Community 300 - "_next_tick"
Cohesion: 0.25
Nodes (8): _next_tick(), test_a_sighting_from_an_earlier_lookup_never_carries_over(), closing_run(), run(), close_mid_scan(), close_before_sighting(), fake_readlink(), close_after_sighting()

### Community 301 - "Báo cáo re-review độc lập SP3-0 vòng 4"
Cohesion: 0.29
Nodes (7): Báo cáo re-review độc lập SP3-0 vòng 4, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 3, R4-01 · P1 · Mở khóa sau disaster recovery chưa có tiêu chí xác nhận lịch sử chặn, R4-02 · P2 · ReadAck cần chọn contract theo loại receipt lưu trên server, R4-03 · P2 · Mã degraded sau disaster recovery còn thiếu trong hợp đồng wire

### Community 304 - "windows"
Cohesion: 0.29
Nodes (7): run, windows, shell, defaults, if, runs-on, timeout-minutes

### Community 305 - "Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03)"
Cohesion: 0.67
Nodes (3): Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03), R4-01 · P1 · Cổng đối soát DR duy nhất `reconcile_skill_blocks` kiểm kê 100% ref snapshot, R4-03 · P2 · Bổ sung `"skill_revocation_history_unknown"` vào hợp đồng wire & fixture SP3-1

### Community 306 - "SignerEnrollment"
Cohesion: 0.05
Nodes (42): find_ssh_keygen(), _enroll_or_verify_signer(), _enrollment(), _invalid(), main(), _parse_args(), _preflight_fresh_config(), _preflight_reset_owner() (+34 more)

### Community 308 - "StoreKernelTx"
Cohesion: 0.08
Nodes (10): SourceSnapshot, _decoded(), _lineage_ref(), _snapshot(), StoreKernelTx, guarded(), __getattr__(), read() (+2 more)

### Community 310 - "retry-safe-sqlite-migration-check"
Cohesion: 0.33
Nodes (5): Pitfalls, Procedure, retry-safe-sqlite-migration-check, Verification, When to use

### Community 312 - "test_t8_closure_privacy_r5_paths.py"
Cohesion: 0.39
Nodes (4): _filtered(), test_r5_path_pattern_spelling_is_enforced(), test_r5_path_pattern_spelling_is_enforced_alongside_the_default_list(), test_r5_unenforceable_path_pattern_is_refused_at_policy_build()

### Community 313 - "gate-windows-aggregate"
Cohesion: 0.33
Nodes (6): if, name, needs, runs-on, timeout-minutes, gate-windows-aggregate

### Community 314 - "matrix"
Cohesion: 0.40
Nodes (6): os, python, strategy, fail-fast, matrix, strategy

### Community 315 - "with"
Cohesion: 0.33
Nodes (6): with, fetch-depth, if-no-files-found, name, path, version

### Community 316 - "Báo cáo re-review độc lập SP3-0 vòng 5"
Cohesion: 0.29
Nodes (7): Báo cáo re-review độc lập SP3-0 vòng 5, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 4, R5-01 · P1 · Mở khóa đã duyệt có thể áp sang snapshot chưa đối soát, R5-02 · P2 · Recovery activation còn trỏ tới tên khóa DR đã thay thế, R5-03 · P2 · Fixture DR chưa kiểm việc giữ handoff và chiếu lại replay

### Community 317 - "operator_entry.py"
Cohesion: 0.05
Nodes (32): _invalid(), _Reader, _sk_flags(), SshSigVerifier, _unauthenticated(), _invalid(), _unauthenticated(), WebAuthnApprovalVerifier (+24 more)

### Community 318 - "Fix Note · Review độc lập SP3-0 (F1–F6)"
Cohesion: 0.29
Nodes (7): F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống (§8.8), F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt `manual_submission` (§8.11), F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Fix Note · Review độc lập SP3-0 (F1–F6), Kiểm tra phần mới sửa & trạng thái đồng bộ SP2-5

### Community 319 - "Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7"
Cohesion: 0.40
Nodes (4): Finding mới, Kết luận, Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7, Đối chiếu nhanh N1–N7

### Community 320 - "Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3"
Cohesion: 0.40
Nodes (4): Finding, Ghi chú, Kết luận, Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3

### Community 321 - "Review vòng 5 (đóng) · Plan SP1 đợt 2"
Cohesion: 0.40
Nodes (4): Finding còn lại, Kết luận, Review vòng 5 (đóng) · Plan SP1 đợt 2, Tổng kết các vòng

### Community 322 - "test_p2_sp2_m1_native_capture_receipt_verification"
Cohesion: 0.36
Nodes (6): CaptureHarnessWithReceipt, test_p2_sp2_m1_native_capture_receipt_verification(), _native_snap_bad_cfg(), _native_snap_bad_scope(), _native_snap_clean(), _native_snap_no_receipt()

### Community 323 - "_make_fake_iphlpapi"
Cohesion: 0.25
Nodes (4): _make_fake_iphlpapi(), test_utc_now_z_windll_precise_filetime_survives_iphlpapi_and_transient_mocks(), test_windows_tcp_table_close_before_lookup_or_zero_pid_is_rejected(), close_before_match()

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

### Community 331 - "assert_kill_retry_outcome"
Cohesion: 0.29
Nodes (4): artifact_rel(), assert_kill_retry_outcome(), assert_only_published_init_files(), assert_real_subprocess_kill_recovers()

### Community 332 - "Báo cáo re-review độc lập SP3-0 vòng 7"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 7, Giới hạn, Phát hiện, Phạm vi và xác minh, R7-01 · P2 · Fixture gán đổi epoch cho thao tác restore riêng policy, R7-02 · P2 · Oracle không đọc CAS mâu thuẫn với việc dựng handoff L0

### Community 333 - "_arm_cancel_on_delivery"
Cohesion: 0.70
Nodes (5): _arm_cancel_on_delivery(), _pause_once_for_cancel(), _wrapped_done(), _wrapped_set_exception(), _wrapped_set_result()

### Community 334 - "ShardRunner"
Cohesion: 0.09
Nodes (31): Call, _extract_usefixtures_names(), FakeClock, _junit_for_shard(), _pytest_calls(), _pytest_phase(), _run_shards(), _selected_pytest_files() (+23 more)

### Community 335 - "SystemClock"
Cohesion: 0.22
Nodes (5): Task 4: Quyền owner-only và đồng hồ, SystemClock, SystemMonotonicClock, test_system_clock_is_utc_aware(), test_system_monotonic_clock_resolves_sub_millisecond()

### Community 336 - "assert_clean_completed_init"
Cohesion: 0.32
Nodes (3): assert_clean_completed_init(), prop_id(), _verify_ca_signed_leaf()

### Community 337 - "platform_traits"
Cohesion: 0.38
Nodes (4): _default_windows_scratch_base(), platform_traits(), system_temp_dir(), _system_temp_dir()

### Community 339 - "Báo cáo re-review độc lập SP3-0 vòng 6"
Cohesion: 0.40
Nodes (5): Báo cáo re-review độc lập SP3-0 vòng 6, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 5, R6-01 · P2 · Fixture replay DR chưa khớp request và response MCP

### Community 340 - "Kết quả O11a qua OpenRouter"
Cohesion: 0.29
Nodes (6): Kết quả chấm cuối O11a/b, Kết quả O11a qua OpenRouter, Kết quả O11a sau nhắc và thay môi trường O11b, Lượt làm rõ M3 và chẩn đoán Codex, O11a/b · Receipt review ngày 05/12/2026, Đính chính cấu hình Claude Code

### Community 342 - "test_kernel_job_worker.py"
Cohesion: 0.10
Nodes (17): digest(), main(), pin(), main(), clock(), _ClosedPolicy, _expect(), _state() (+9 more)

### Community 343 - "require_opaque_id"
Cohesion: 0.02
Nodes (87): 11-Lens Table (Whole SP2-4 Change), Defect Classes Caught & Fixed During Integration and Audit, Evidence Receipts (Outside Repo Tree), Finding C — Fail-Closed Store v8 Upgrade Guard (`apply_handoff_store_v8`), Request for Independent Reviewer, SP2-4 Pre-Review Note (11-Lens Self-Audit), 1. Invariant, Finding 1 (P2) — `events_since_agent` Must Track Cumulative Committed Events Since the Last Agent Write (+79 more)

### Community 348 - "test_canonical.py"
Cohesion: 0.33
Nodes (5): test_canonical_digest_rejects_non_json_and_float_quantities(), test_canonical_digest_uses_utf8_not_ascii_escapes(), test_canonical_json_ascii_fast_path_equivalence_and_non_ascii_preservation(), test_digest_bytes_hashes_exact_delivered_bytes(), test_digest_bytes_requires_bytes()

### Community 349 - "JobExecutor"
Cohesion: 0.03
Nodes (44): Hợp đồng dùng chung xuyên suốt `SP2-1`..`SP2-5`, WorkerCommand, WorkerCompleted, WorkerFailed, WorkerUsage, JobContext, JobExecutor, JobHandlerError (+36 more)

### Community 350 - "WorkspaceBinding"
Cohesion: 0.08
Nodes (13): Finding mới, Ghi chú, Kết luận, Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài, observe_within_budget(), WorkspaceBinding, SnapshotDescriptor, SnapshotObservation (+5 more)

### Community 370 - "test_windows_m1_workflow_fallback_selector_behavior"
Cohesion: 0.40
Nodes (3): test_windows_m1_workflow_fallback_selector_behavior(), _git(), _run_case()

### Community 371 - "Review trước triển khai · SP1 đợt 2"
Cohesion: 0.50
Nodes (4): Lượt 1, Lượt 2 và kết luận, Review trước triển khai · SP1 đợt 2, Đối chiếu phạm vi

### Community 372 - "_dead_letter"
Cohesion: 0.33
Nodes (4): _dead_letter(), fail(), next_item(), SyntheticJobError

### Community 373 - "MonkeyPatch"
Cohesion: 0.16
Nodes (15): _fsync_directory(), full_fsync(), directory_fd_from_a_file(), fail_full_fsync(), full_fsync(), FakeFcntl, file_fd(), spy_fsync() (+7 more)

### Community 376 - "record_sends_by_connection"
Cohesion: 0.33
Nodes (3): record_sends_by_connection(), frames_done(), wait_for_frames()

### Community 380 - "SP3-0 · Fix note sau review toàn bộ SP3"
Cohesion: 0.40
Nodes (4): F6 · Receipt khi đọc skill, Rà mã sản phẩm SP3-1, Rà độc lập gói A, SP3-0 · Fix note sau review toàn bộ SP3

### Community 381 - "LedgerEntry"
Cohesion: 0.07
Nodes (29): _apply_provider_settled(), _corrupt(), _decoded(), _int(), JobsProjection, kernel_job_extensions(), _meta(), _one_row() (+21 more)

### Community 382 - "intercept_sends"
Cohesion: 0.40
Nodes (3): intercept_sends(), wrap(), send()

### Community 385 - "assert_not_skill_or_internal_target"
Cohesion: 0.07
Nodes (23): 1. Bảng kiểm 11 Lens (`skills/review-lens/SKILL.md`), 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1, 3. Yêu cầu dành cho Reviewer độc lập, SP3-0 Pre-Review Note (11-Lens Check), Bản đồ file và hợp đồng dùng chung, Global Constraints, Hợp đồng dùng chung xuyên suốt `I3-1`..`I3-5`, I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash (+15 more)

### Community 386 - "scenario_plan"
Cohesion: 0.40
Nodes (4): before_job_recover(), scenario_plan(), plan(), scenario_refs()

### Community 404 - "Báo cáo re-review độc lập SP3-0 vòng 8"
Cohesion: 0.50
Nodes (4): Báo cáo re-review độc lập SP3-0 vòng 8, Kiểm tra đã chạy, Kết quả, Phạm vi

### Community 408 - "inc2_native_owner.py"
Cohesion: 0.03
Nodes (90): test_t9_r07_collector_submit_and_finalizer_start_failures_preserve_worker_and_cleanup(), test_t9_r07_slow_collector_off_deadline_and_concurrent_calls(), _call(), _mock_lookup(), test_utc_now_z_aligned_with_process_creation_clock_and_sub_millisecond_progression(), _holders_on_third(), test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline(), _gated_lookup() (+82 more)

## Knowledge Gaps
- **1 isolated node(s):** `super-brain2`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 5917 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **96 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `BrainError` connect `BrainError` to `Scope`, `_outbox_seq.py`, `rendering.py`, `time`, `FakeClock`, `fake_link`, `KindRegistry`, `test_kernel_daemon.py`, `prepare_data_root`, `ApplyJournal`, `permissions.py`, `ApprovalMessage`, `os_adapters`, `test_i4_r4_remediation.py`, `SessionStore`, `KindRegistry`, `KernelIdempotencyStore`, `restore_store`, `ArtifactReadAck`, `staged`, `test_windows_r18_f4_executor_post_harden_and_post_move_rechecks`, `ResourceDigest`, `ApprovalChannel`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_Env`, `RiskResource`, `parametrize`, `.at`, `._enqueue_record`, `PolicyApplyAuthority`, `FakeClock`, `test_r55_codex_r48_rollback_remediations`, `JobService`, `test_apply_backup_mode.py`, `os`, `_policy_approvals.py`, `RiskLevel`, `test_signer_and_layer2_authority.py`, `test_doctor_fail_closed_security_anti_fallback_and_lock_probe_ordering`, `run_gate`, `Path`, `FixtureKernelDomain`, `KernelTx`, `enqueue_job`, `test_kernel_native_receipt_contract.py`, `parse_json`, `open_runtime`, `privacy.py`, `DaemonDoctorRunner`, `doctor_entry.py`, `CallResult`, `test_t8_review_p01_r3_spellings.py`, `ProducerCaptureGap`, `test_kernel_lineage.py`, `KernelRecord`, `PrivacyFilter`, `KernelBridge`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `OwnerSession`, `test_cas.py`, `test_i4_vanished_entry_walk.py`, `json_hook_groups.py`, `KernelTx`, `test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation`, `test_kernel_receipts.py`, `pytest`, `test_durable.py`, `JobRecord`, `test_t8_review_w01_canonical_reuse.py`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `_settle_scenario`, `application/doctor.py`, `_owner_loop_queue.py`, `permissions.py`, `WriterLease`, `get_shared_t7_transport_template`, `schema.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `test_loopback_frames.py`, `test_remediation_i2_t3_lineage.py`, `reopen_kernel_job_runtime`, `Path`, `test_cas_gc.py`, `test_capture_envelope_and_privacy.py`, `test_remediation_c01_wal_admission.py`, `harness/_common.py`, `test_kernel_privacy.py`, `PolicyStore`, `core/kernel.py`, `OsLockFactory`, `seed_repo_grant`, `test_r24_01_backup_stat_brain_io_error_preserves_rolling_back_for_retry`, `LoopbackServer`, `application/skills.py`, `_policy_accounting.py`, `test_remediation_c08_r6_root_itself.py`, `Scope`, `OwnerLoop`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `create_store_backup`, `open_test_loopback_transport`, `test_windows_r20_f1_f2_authority_and_sync_durability`, `._check`, `test_remediation_c04_r2_cas_siblings.py`, `_AdmittedOwnerSession`, `test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy`, `.reconcile_skill_blocks`, `_doctor_storage_probes.py`, `test_t8_review_w01_private_equivalence.py`, `_daemon_health.py`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `InstalledMcpPipeSession`, `test_remediation_c04_cas_shard_boundary.py`, `_policy_mutations.py`, `SignerRecord`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `owner_entry.py`, `make_operator_executor`, `init_entry.py`, `AuthGate`, `_doctor_fix.py`, `bootstrap_templates.py`, `_posix_dev_ino_sim`, `_log_rotate.py`, `test_doctor_fix.py`, `LoopbackTarget`, `run_online_doctor_fix`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `test_i4_a1_a2_job_lifecycle.py`, `review_web_entry.py`, `inc3_crash_cases.py`, `Path`, `Path`, `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`, `collect`, `OwnerReply`, `_verified_store`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `early_policy_backup`, `doctor_probes_sp2.py`, `test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations`, `_doctor_reader.py`, `test_kinds.py`, `test_cli_review_continue_and_operator_proposal_continue`, `_hook_adapter_bridge.py`, `.rebuild_projections`, `.get_proposal`, `AsyncThunkNotifier`, `Scope`, `doctor_probes_sp2_store.py`, `Path`, `test_metadata_writes_on_a_full_disk_are_storage_full`, `storage/workspaces.py`, `test_t8_closure_wire.py`, `RecipientProfile`, `_continuity_schema.py`, `PhysicalObjectId`, `test_i4_r7_remediation.py`, `PolicySessionMixin`, `init_store`, `os/workspaces.py`, `_run_main`, `PermissionProblem`, `core/errors.py`, `PolicyView`, `FailingParentSync`, `WindowsPublisher`, `CaptureBatchCommand`, `Intent`, `_wire_catalog.py`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `json`, `_tls_identity.py`, `test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap`, `test_conflicting_core_kind_or_holder_name_is_refused`, `test_windows_r19_f4_int_rb_hold_and_f5_delete_only_cross_volume`, `OsAdapters`, `threading`, `test_t8_closure_prequeue.py`, `test_windows_missing_root_and_acl_probe_error_fail_closed_across_direct_and_ended_grant_recovery`, `assert_unowned_stage_named_case_preserved`, `SignerEnrollment`, `StoreKernelTx`, `test_t8_closure_privacy_r5_paths.py`, `operator_entry.py`, `test_kernel_job_worker.py`, `require_opaque_id`, `test_canonical.py`, `JobExecutor`, `WorkspaceBinding`, `MonkeyPatch`, `LedgerEntry`, `assert_not_skill_or_internal_target`?**
  _High betweenness centrality (0.202) - this node is a cross-community bridge._
- **Are the 953 inferred relationships involving `BrainError` (e.g. with `Đã hoàn thiện trong kernel SP1 đợt 2` and `Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện`) actually correct?**
  _`BrainError` has 953 INFERRED edges - model-reasoned connections that need verification._
- **What connects `super-brain2` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Scope` be split into smaller, more focused modules?**
  _Cohesion score 0.03786468032278088 - nodes in this community are weakly interconnected._
- **Why does `ErrorCode` connect `_policy_approvals.py` to `Scope`, `_outbox_seq.py`, `rendering.py`, `time`, `FakeClock`, `fake_link`, `KindRegistry`, `test_kernel_daemon.py`, `prepare_data_root`, `ApplyJournal`, `permissions.py`, `ApprovalMessage`, `os_adapters`, `test_i4_r4_remediation.py`, `SessionStore`, `KindRegistry`, `KernelIdempotencyStore`, `restore_store`, `ArtifactReadAck`, `staged`, `ResourceDigest`, `ApprovalChannel`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_Env`, `BrainError`, `RiskResource`, `.at`, `._enqueue_record`, `PolicyApplyAuthority`, `FakeClock`, `JobService`, `os`, `RiskLevel`, `test_signer_and_layer2_authority.py`, `test_doctor_fail_closed_security_anti_fallback_and_lock_probe_ordering`, `Path`, `FixtureKernelDomain`, `KernelTx`, `enqueue_job`, `parse_json`, `open_runtime`, `privacy.py`, `DaemonDoctorRunner`, `doctor_entry.py`, `CallResult`, `test_t8_review_p01_r3_spellings.py`, `ProducerCaptureGap`, `PrivacyFilter`, `KernelBridge`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `OwnerSession`, `test_cas.py`, `test_i4_vanished_entry_walk.py`, `json_hook_groups.py`, `test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation`, `test_kernel_receipts.py`, `pytest`, `test_durable.py`, `JobRecord`, `test_t8_review_w01_canonical_reuse.py`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `_settle_scenario`, `TransportTemplate`, `_owner_loop_queue.py`, `permissions.py`, `WriterLease`, `get_shared_t7_transport_template`, `schema.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `test_loopback_frames.py`, `test_remediation_i2_t3_lineage.py`, `reopen_kernel_job_runtime`, `Path`, `test_cas_gc.py`, `test_capture_envelope_and_privacy.py`, `test_remediation_c01_wal_admission.py`, `harness/_common.py`, `test_kernel_privacy.py`, `PolicyStore`, `core/kernel.py`, `OsLockFactory`, `seed_repo_grant`, `LoopbackServer`, `application/skills.py`, `_policy_accounting.py`, `_ArbiterTestSession`, `test_remediation_c08_r6_root_itself.py`, `Scope`, `OwnerLoop`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `create_store_backup`, `open_test_loopback_transport`, `test_i4_r6_job_payload_holder.py`, `test_remediation_c04_r2_cas_siblings.py`, `_AdmittedOwnerSession`, `test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy`, `.reconcile_skill_blocks`, `_doctor_storage_probes.py`, `test_t8_review_w01_private_equivalence.py`, `_daemon_health.py`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `test_remediation_c04_cas_shard_boundary.py`, `_policy_mutations.py`, `SignerRecord`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `owner_entry.py`, `init_entry.py`, `AuthGate`, `_doctor_fix.py`, `bootstrap_templates.py`, `fixture_daemon`, `_log_rotate.py`, `test_doctor_fix.py`, `LoopbackTarget`, `run_online_doctor_fix`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `test_i4_a1_a2_job_lifecycle.py`, `review_web_entry.py`, `test_i2_close_01_transport_stdio.py`, `inc3_crash_cases.py`, `Path`, `Path`, `OwnerReply`, `_verified_store`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `measure`, `early_policy_backup`, `doctor_probes_sp2.py`, `_doctor_reader.py`, `test_kinds.py`, `test_cli_review_continue_and_operator_proposal_continue`, `_hook_adapter_bridge.py`, `.rebuild_projections`, `.get_proposal`, `AsyncThunkNotifier`, `Scope`, `Path`, `test_metadata_writes_on_a_full_disk_are_storage_full`, `test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards`, `run_fixture_rehearsal`, `storage/workspaces.py`, `test_t8_closure_wire.py`, `RecipientProfile`, `_continuity_schema.py`, `PhysicalObjectId`, `test_i4_r7_remediation.py`, `PolicySessionMixin`, `init_store`, `os/workspaces.py`, `_run_main`, `PermissionProblem`, `_init_doctor_root`, `core/errors.py`, `PolicyView`, `FailingParentSync`, `WindowsPublisher`, `CaptureBatchCommand`, `Intent`, `_wire_catalog.py`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `json`, `_tls_identity.py`, `test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap`, `test_conflicting_core_kind_or_holder_name_is_refused`, `main.py`, `OsAdapters`, `threading`, `test_t8_closure_prequeue.py`, `assert_unowned_stage_named_case_preserved`, `SignerEnrollment`, `test_t8_closure_privacy_r5_paths.py`, `operator_entry.py`, `test_kernel_job_worker.py`, `require_opaque_id`, `test_canonical.py`, `JobExecutor`, `WorkspaceBinding`, `MonkeyPatch`, `LedgerEntry`, `assert_not_skill_or_internal_target`?**
  _High betweenness centrality (0.120) - this node is a cross-community bridge._
- **Are the 1278 inferred relationships involving `ErrorCode` (e.g. with `Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`)` and `Global Constraints`) actually correct?**
  _`ErrorCode` has 1278 INFERRED edges - model-reasoned connections that need verification._
- **Should `_outbox_seq.py` be split into smaller, more focused modules?**
  _Cohesion score 0.04741641337386018 - nodes in this community are weakly interconnected._