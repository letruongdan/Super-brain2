# Graph Report - execute_sprint_3_plan  (2026-12-06)

## Corpus Check
- 700 files · ~1,239,719 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .lock 1)

## Summary
- 18704 nodes · 78884 edges · 434 communities (335 shown, 99 thin omitted)
- Extraction: 78% EXTRACTED · 22% INFERRED · 0% AMBIGUOUS · INFERRED: 17456 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `bcfe07a1`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Scope
- rendering.py
- time
- _outbox_seq.py
- test_apply_backup_mode.py
- test_ledger.py
- test_kernel_daemon.py
- test_i4_rereview_remediation.py
- PhysicalObjectId
- ApplyJournal
- permissions.py
- ApprovalMessage
- SkillCandidateRow
- test_i4_r4_remediation.py
- assert_not_skill_or_internal_target
- KindRegistry
- Path
- doctor_probes_sp2.py
- os
- KernelTx
- _doctor_fix_wiring.py
- PolicyStore
- test_kernel_send_attempts.py
- JsonValue
- os_adapters
- test_i4_owner_thread_remediation.py
- _Env
- _wire_handoff.py
- inc2_native.py
- _handoff_types.py
- .at
- ._locked
- Path
- FakeClock
- is_managed_group
- JobService
- test_native_hook_config_schema.py
- stat
- _policy_approvals.py
- continuity.py
- test_signer_and_layer2_authority.py
- early_policy_backup
- run_gate
- test_r55_pinned_file_permission_helpers
- KernelBridge
- KernelTx
- enqueue_job
- test_kernel_native_receipt_contract.py
- canonical_json
- os_adapters
- privacy.py
- DaemonDoctorRunner
- doctor_entry.py
- CallResult
- test_gate_receipt.py
- test_t8_review_p01_r3_spellings.py
- ProducerCaptureGap
- test_kernel_lineage.py
- KernelRecord
- test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses
- PrivacyFilter
- KernelPolicyPort
- .test_shutdown_drains_with_one_grace_and_closes_transport
- test_i4_r3_remediation.py
- OwnerSession
- _observe_raw_file_io
- Store
- test_i4_vanished_entry_walk.py
- revision_conflict
- SkillStore
- test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation
- ContentStore
- open_runtime
- test_durable.py
- JobRecord
- process_started_at_for_pid
- test_sp2_5_production_wiring.py
- test_i4_r7_leased_payload_settlement.py
- _settle_scenario
- test_owner_driver_non_release_error_quiesced_and_timeout_logging
- test_kernel_receipts.py
- _owner_loop_queue.py
- permissions.py
- WriterLease
- test_t9_client_sighting.py
- normalize_call
- schema.py
- test_i2_close_01_wire_replay.py
- test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises
- BoundedJsonWorker
- Runtime
- Path
- ErrorCode
- test_remediation_i2_t3_lineage.py
- StoreProposalAdapter
- Path
- LoopbackTransportError
- Path
- test_capture_envelope_and_privacy.py
- Inc2ChildProcess
- test_remediation_c01_wal_admission.py
- harness/_common.py
- test_kernel_privacy.py
- test_t8_closure_privacy.py
- verify_backup
- test_cas_gc.py
- run_gate_with_real_preflight
- perform_socket_readiness_probe
- ProjectionHandler
- Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan
- LoopbackServer
- test_remediation_c08_gate_environment.py
- Clock
- _policy_accounting.py
- _ArbiterTestSession
- test_remediation_c08_r6_root_itself.py
- Scope
- _drive
- _run_restore_store
- test_outbox_slot_ownership.py
- test_t9_libproc_client_pid.py
- Path
- test_win32_job_object_lifecycle_and_non_win32_graceful_noop
- _handoff_schema.py
- submit_episode
- test_outbox_durability_and_limits.py
- PermissionGuard
- FakeClock
- _run_migrate_child
- test_sp2_5_production_wiring.py
- run_hook
- bootstrap_entry.py
- _skill_restore.py
- _grant_wide_access
- SupervisorRestartResult
- test_privacy_canary_absent_from_durable_and_observed_outputs
- storage/jobs.py
- test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy
- Runbook · `brain doctor`
- test_t8_review_p01_n01_linear.py
- test_t8_review_w01_private_equivalence.py
- require_aware_utc
- test_remediation_i2_t4a.py
- storage/skills.py
- test_t8_closure_privacy_r2_gates.py
- Super-brain2: thiết kế hệ thống tổng thể
- test_t9_checkout_spelling.py
- test_outbox_r8_migration_and_limits.py
- PolicySkillMixin
- InstalledMcpPipeSession
- .claim_and_execute
- test_remediation_c04_cas_shard_boundary.py
- store_rows
- Intent
- test_codex_remediation_c1_c3_i6_i9_m2
- crash_cases.py
- test_i4_r8_doctor_integrity_settle.py
- test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals
- make_operator_executor
- Path
- ._retry_or_dead_letter
- BrainError
- NativeHostReceipt
- _posix_dev_ino_sim
- WorkspaceBinding
- test_tls_expiring_health_zero_request_io_while_periodic_doctor_due
- test_gate_time_budget.py
- _log_rotate.py
- test_bounded_worker.py
- doctor_probes_sp2.py
- test_doctor_fix_fail_closed_security_anti_fallback_and_lock_ordering
- LoopbackTransportError
- serve_config_path
- _safe_hooks
- test_doctor_snapshot_groups_and_durability_tier
- Kế hoạch trích xuất Super-brain2
- test_i4_a1_a2_job_lifecycle.py
- _TextScans
- IdGenerator
- review_web_entry.py
- test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches
- inc3_crash_cases.py
- AuthGate
- Path
- test_imports.py
- fake_link
- _ControllableOffsetClock
- .reconcile_skill_blocks
- collect
- HarnessCaptureContext
- _NonOwnerParentPermissions
- read_restore_epoch
- LockHandle
- test_i2_close_01_canonical_compat.py
- test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths
- PolicySessionMixin
- _PathMatcher
- test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator
- _skill_delivery_store.py
- 2026-11-26-sp3-skill-loop.md
- test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations
- test_t9_ci_checkout_bytes.py
- test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order
- _doctor_reader.py
- test_t8_closure_privacy_r2_gates.py
- .reconcile_skill_blocks
- test_kinds.py
- test_cli_review_continue_and_operator_proposal_continue
- test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks
- 2. Sibling Sweep
- assert_not_stored_policy_not_holder_ack_pair
- test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification
- Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native
- _Glob
- _hook_adapter_bridge.py
- classify_below_root_failure
- AuthSnapshot
- harness/__init__.py
- ast
- The lenses
- The lenses
- The lenses
- test_stop_before_ready_does_not_depend_on_background_event_conversion
- test_metadata_writes_on_a_full_disk_are_storage_full
- with
- test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards
- _skill_schema.py
- IdempotencyRow
- test_t8_closure_wire.py
- _drive
- test_win32_failed_child_setup_releases_owned_resources
- Trace
- TransportTemplate
- locks.py
- _ScandirStatEntryProxy
- gate-windows-worker
- _FakeTlsLoopbackServer
- test_t8_closure_privacy_r5_shapes.py
- verify_launch_checkout
- verify_live_layer2_harness
- Connection
- 2. Sibling sweep
- durable.py
- physical_checkout
- Txn
- test_n03_long_wrapper_run_token_is_decided_in_linear_time
- .__init__
- RealPytestRunner
- test_codex_remediation_c3_i5_i11
- pytest
- Path
- FailingParentSync
- Counter
- test_t8_closure_privacy_r4_literals.py
- is_seq_acked_in_pages
- plan_claude_bootstrap
- test_outbox_r9_ack_cursor_bounds.py
- WindowsPublisher
- Super-brain2 Parallel Development Implementation Plan
- make_bootstrap_auth
- steps
- UnforeseenPreflightError
- .path
- _wire_catalog.py
- test_a_retry_in_a_new_process_syncs_cas_before_the_ref
- sp2_crash_child.py
- gate-macos-aggregate
- _AfterFlushClock
- toml_tables.py
- architecture/test_remediation_i2_os01.py
- fixture_daemon
- Phát hiện
- Phát hiện cần xử lý
- ToolCommand
- worker
- _checkout_config.py
- test_any_exception_from_the_real_probe_is_a_reason
- Ready
- test_preadmission_scratch_resists_squatted_tmp_and_rejects_symlink_scratch_base
- ._rebind_live
- Plan triển khai SP3 · Vòng skill
- portability
- test_t8_closure_privacy_r3_casefold.py
- TrackingSocket
- 5. Danh tính, bản ghi và lưu trữ
- _serve_daemon
- test_posix_append_never_drops_a_record_when_its_lock_stays_contended
- Phát hiện
- test_windows_m1_workflow_fallback_selector_behavior
- GIT_CONFIG_COUNT
- _run_doctor_fix_offline
- _SilentRequestParser
- test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access
- Bàn giao SP1 đợt 1: nền tảng storage
- KernelPrivacyScanner
- test_t9_privacy_non_retention.py
- Báo cáo re-review độc lập SP3-0 vòng 4
- platform_traits
- windows
- 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6)
- OsAdapters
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
- continuity_refresh_handler
- test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage
- gate
- gate-macos-worker
- on
- env
- scope
- on
- test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race
- test_writable_shim_observes_commit_unknown_before_release
- Báo cáo re-review độc lập SP3-0 vòng 7
- test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe
- ShardRunner
- SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan
- _FailOnSecondWriteBuffer
- verify_profile_tls_identity
- Báo cáo re-review độc lập SP3-0 vòng 6
- Kết quả O11a qua OpenRouter
- PathSafety
- test_lock.py
- _kernel_base.py
- spawn_serve_child
- AGENTS.md
- CLAUDE.md
- 6. Contract `mcp-tools-v2` (Q17)
- _ItemQueue
- WorkspaceBinding
- super-brain2
- workspace_transition_matches
- init_store_cloned
- ReservationPhase
- _explicit_owner_adapters
- FakeClock
- _decode
- FakeFcntl
- fake_unsupported_ace
- _CommandQueue
- _RetryLane
- _BrokenStdout
- SP3-0 · Fix note sau review toàn bộ SP3
- LedgerEntry
- replies_done
- 5. Phân loại lỗi, redaction và quy tắc stop/cleanup
- SP3-0 Pre-Review Note (11-Lens Check)
- _check_chain_no_links
- _inject_close_fail_2
- test_t9_r05_win32_job_pids_cap_break_on_large_assigned_count
- main
- test_installed_serve_process_wait_ready_requires_tls_handshake_acceptance
- Fix Note · Re-review SP3-0 Vòng 3 (R3-01..R3-04)
- Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03)
- Báo cáo re-review độc lập SP3-0 vòng 8
- inc2_native_owner.py
- O11c · Cửa sổ công việc Super-brain2
- _slow_ident_wrap
- visit
- KernelIdempotencyStore
- ports/skills.py
- tls_pair
- _ConfigObserved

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
- `Mã trạng thái và stage lỗi chuẩn` --references--> `AuthGrantStamp`  [INFERRED]
  docs/design/sp1-increment2-native-checklist.md → src/superbrain/core/_kernel_daemon.py

## Import Cycles
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_i34_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc4_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/sp2_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `src/superbrain/storage/_handoff_delivery.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_delivery.py`
- 2-file cycle: `src/superbrain/storage/_handoff_reads.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_reads.py`
- 2-file cycle: `src/superbrain/storage/_handoff_apply.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_apply.py`
- 2-file cycle: `src/superbrain/storage/_handoff_mutations.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_mutations.py`
- 2-file cycle: `src/superbrain/storage/_handoff_headers.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_headers.py`
- 2-file cycle: `src/superbrain/application/_handoff_prepare.py -> src/superbrain/application/handoff_service.py -> src/superbrain/application/_handoff_prepare.py`
- 2-file cycle: `src/superbrain/application/_handoff_render.py -> src/superbrain/application/handoff_service.py -> src/superbrain/application/_handoff_render.py`
- 2-file cycle: `src/superbrain/composition/_daemon_serve_config.py -> src/superbrain/composition/daemon_entry.py -> src/superbrain/composition/_daemon_serve_config.py`
- 2-file cycle: `src/superbrain/composition/_daemon_session.py -> src/superbrain/composition/_daemon_session_work.py -> src/superbrain/composition/_daemon_session.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_ops.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_work.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/application/_approvals_actions.py -> src/superbrain/application/approvals.py -> src/superbrain/application/_approvals_actions.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_server.py -> src/superbrain/cli_api/_loopback_server_flow.py -> src/superbrain/cli_api/_loopback_server.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_connect.py -> src/superbrain/cli_api/loopback.py -> src/superbrain/cli_api/_loopback_connect.py`
- 2-file cycle: `src/superbrain/application/_owner_loop_queue.py -> src/superbrain/application/owner_loop.py -> src/superbrain/application/_owner_loop_queue.py`
- 2-file cycle: `src/superbrain/core/_wire_normalize.py -> src/superbrain/core/wire.py -> src/superbrain/core/_wire_normalize.py`

## Communities (434 total, 99 thin omitted)

### Community 0 - "Scope"
Cohesion: 0.04
Nodes (76): Finding B — Architecture Layer Boundaries (`ports` / `storage` vs `domain`), 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `prepare_task` Degraded Codes for `discover` and `work`, SP2-4 Review Fix Note (`9c4c738` -> Remediation Round 3), 2. Sibling Sweep, 1. Invariant (+68 more)

### Community 2 - "rendering.py"
Cohesion: 0.06
Nodes (42): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — Header L1/L2 Must Carry Committed `agent_ref` and `observed_ref`, Finding 2 (P2) — L2 `revision_history` Must Include Causal Prior Revisions Within 256 KB Budget Across Restores (+34 more)

### Community 3 - "time"
Cohesion: 0.04
Nodes (31): _trace_abort_all(), _trace_finish(), _trace_join(), _trace_holders(), _trace_lookup(), _trace_started(), _append_thread_lock(), atomic_append_no_follow() (+23 more)

### Community 4 - "_outbox_seq.py"
Cohesion: 0.06
Nodes (50): merge_acked_ranges(), split_contig_and_sparse(), backfill_binding_digest_if_missing(), binding_row(), bucket_name_for_key(), count_all_bindings(), _gap_fenced(), HookBindingRecord (+42 more)

### Community 5 - "test_apply_backup_mode.py"
Cohesion: 0.01
Nodes (305): merge_json_keys(), SharedConfigMergerAdapter, reconcile_and_classify_journals(), RecoveryReport, TargetWriteInput, make_lazy_ssh_verifier(), RiskResource, PolicyApplyAuthority (+297 more)

### Community 6 - "test_ledger.py"
Cohesion: 0.09
Nodes (45): counter(), CounterProjection, append_n(), callers_of(), refers(), visit(), capture(), counter_in() (+37 more)

### Community 7 - "test_kernel_daemon.py"
Cohesion: 0.03
Nodes (66): Thứ tự thực hiện 6a–6b, create_daemon_owner_loop(), _factory(), DaemonTestHooks, RecoveryCounts, _act(), _artifact_args(), _assert_tcp_listening() (+58 more)

### Community 8 - "test_i4_rereview_remediation.py"
Cohesion: 0.05
Nodes (43): _post_tls(), _ssh_sig_b64(), _run_online_restore(), _is_under(), _faulty_snapshot(), _check(), _CountingOutbox, _drain_owner() (+35 more)

### Community 9 - "PhysicalObjectId"
Cohesion: 0.01
Nodes (81): ApplyJournal và recovery_grant (SP1 đợt 3, I3-3), Bản đồ file và hợp đồng dùng chung, Global Constraints, I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash, I3-3 · Hướng phục hồi (`direction`), `recovery_grant` và ma trận điểm crash từ wheel, Phân công module theo task, Quy trình nghiệm thu mỗi task, SP1 đợt 3 · Bootstrap, review/apply và restore — Implementation Plan (+73 more)

### Community 10 - "ApplyJournal"
Cohesion: 0.04
Nodes (120): I3-2 · `ChangeProposal`, hợp nhất file dùng chung và publish theo `ApplyJournal`, _is_applied_rollback_journal(), _project_missing_turns(), _record_failed_journal(), _save_recovery_marker(), _settle_case93_ended_grant(), _validate_turn_approval(), _verify_applied_on_disk() (+112 more)

### Community 11 - "permissions.py"
Cohesion: 0.10
Nodes (9): _FileIdInfo, win_physical_id_from_handle(), win_pinned_restore_file_acl(), win_pinned_security_descriptor(), integrity_level(), integrity_level_name(), is_app_container(), _open_token() (+1 more)

### Community 12 - "ApprovalMessage"
Cohesion: 0.01
Nodes (187): I3-1 · Signer, cổng duyệt ba lớp và khởi tạo kho (`brain init`), I3-5 · Trang duyệt `review_web`, cài rule §7.4 và bàn giao sang Đợt 4 / SP2, AdapterBootstrapPlanner, merge_markdown_block(), BootstrapProposalHandler, prepare_proposal_challenge(), create_bootstrap_proposal(), _validate_abs_path() (+179 more)

### Community 13 - "SkillCandidateRow"
Cohesion: 0.11
Nodes (3): C3 — Resource `executable` loss on text-only `skill_patch` & denylist risk classifier gaps, SkillCandidateRow, StoredSkillResourceMeta

### Community 14 - "test_i4_r4_remediation.py"
Cohesion: 0.05
Nodes (61): _checkout(), _doctor_jobs(), _job_payload(), _ReadGate, _brief(), _complete_checkout_run(), _data(), _EnqueueTx (+53 more)

### Community 15 - "assert_not_skill_or_internal_target"
Cohesion: 0.20
Nodes (8): assert_not_skill_or_internal_target(), _collapse_path_tokens(), _contains_segment_subsequence(), normalize_proposal_rel_path(), _unsafe(), _validate_path_segment(), test_r02_q25_ntfs_trailing_dot_space_reserved_devices_and_relative_root(), test_r06_q25_bans_repo_scoped_skill_dir_target_roots()

### Community 16 - "KindRegistry"
Cohesion: 0.02
Nodes (114): Cách đọc bảng, Migrate, Bàn giao đợt 1, File Structure, Global Constraints, Manifest trích xuất, Phạm vi của đợt 1, Quyết định chốt trong plan này (+106 more)

### Community 17 - "Path"
Cohesion: 0.08
Nodes (46): aggregate_partition_receipts(), _assert_observed_worker_reads(), _build_r42_binding_fixture(), _create_cyclic_link_pair(), _forbidden_io_events(), _make_dir_link(), _make_worker_attempt(), _probe_dir_rename_blocked() (+38 more)

### Community 18 - "doctor_probes_sp2.py"
Cohesion: 0.08
Nodes (24): _as_list(), check_daemon(), check_harness_and_subsystems(), check_identity(), check_permissions_privacy_retention(), CheckBuilder, clip_report_str(), DoctorCheckItem (+16 more)

### Community 19 - "os"
Cohesion: 0.02
Nodes (91): digest(), main(), pin(), _lock(), _OsOutboxFileLock, _unlock(), _fast_abs_str(), is_link() (+83 more)

### Community 20 - "KernelTx"
Cohesion: 0.06
Nodes (16): I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions, I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`), Important Findings, I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills, Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`), Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay, KernelTx, _body() (+8 more)

### Community 21 - "_doctor_fix_wiring.py"
Cohesion: 0.06
Nodes (28): 3. Phạm vi và giới hạn, _assert_expected_entry_type(), build_fix_response(), build_interrupted_fix_response(), execute_post_open_fixes(), FixInterrupted, _is_link(), make_action_outcome() (+20 more)

### Community 22 - "PolicyStore"
Cohesion: 0.05
Nodes (32): _check_q25(), layer2_drift_detected(), IntentKind, _run(), PolicyStore, capture(), test_busy_policy_database_is_store_busy(), test_closed_policy_store_cannot_be_used() (+24 more)

### Community 23 - "test_kernel_send_attempts.py"
Cohesion: 0.08
Nodes (59): Important #6 (I8) — Historical Handoff `ReadAck` Replay with `artifact_kind="handoff"`, 5. Important #3 (I8) — Mixed Handoff & Skill `read_acks` Batch Replay, 2. Important #1 (I8) — Scaled Mixed Handoff & Skill `read_acks` Replay (Up to 1,024 ACKs), 2. P1 (I8) — Bidirectional Mixed-Era `read_acks` Verification (`("strip_kind", "add_kind")`), Task 1 · Schema canonical, codec và catalog, verify_request_hmac(), digest_bytes(), new_id() (+51 more)

### Community 24 - "JsonValue"
Cohesion: 0.02
Nodes (74): I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking, _commit_proposal_action(), _prepare_enroll(), _prepare_proposal_action(), _prepare_restore(), OperatorService, _checked_on_owner(), _step() (+66 more)

### Community 25 - "os_adapters"
Cohesion: 0.04
Nodes (65): _ack(), _bucket_keys(), _enqueue_hook(), _has_v4_artifact(), _invoke_stream_op(), _legacy_probe_script(), _mk_event(), _mk_gap() (+57 more)

### Community 26 - "test_i4_owner_thread_remediation.py"
Cohesion: 0.06
Nodes (50): _acl_or_mode(), _running_serve(), _bg(), _on_ready(), _call_report(), test_f8_7_doctor_fix_refused_for_non_store_owner_operator(), _BlockingPermissions, _doctor_job_states() (+42 more)

### Community 27 - "_Env"
Cohesion: 0.05
Nodes (43): enqueue(), _cli(), _commit_other_owner_runs(), _op(), _deep_health(), _drop_store_owner(), _Env, _LeakyPermissions (+35 more)

### Community 28 - "_wire_handoff.py"
Cohesion: 0.08
Nodes (38): C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads, check_utf8_strict(), decode_skill_resource_bytes(), validate_resource_relpath(), check_wire_keys(), _require_dict(), require_nonempty_wire_text(), _require_unique_opaque_id_list() (+30 more)

### Community 29 - "inc2_native.py"
Cohesion: 0.11
Nodes (44): test_t9_r03_strict_owner_parsers_and_terminal_facts_consistency(), test_t9_r03_tool_scope_symmetry_and_d8_terminal_shape(), _check_physical_path(), EvidenceIndex, _is_link_or_reparse(), _load_verified_artifacts(), _opt_port(), _opt_pos_int() (+36 more)

### Community 30 - "_handoff_types.py"
Cohesion: 0.08
Nodes (19): _seq(), _check_keys(), HandoffClosedChange, HandoffConstraint, HandoffConstraintChange, HandoffDecision, HandoffLive, HandoffLongRunning (+11 more)

### Community 31 - ".at"
Cohesion: 0.02
Nodes (191): 2. Ma trận Version Fence (`SP3-2` / `SP3-6`, Review Lens #3), 3.2 Bảng trạng thái đầy đủ của một Skill Revision (`spec_locked` + `proposed_pending_review`), Bảng đo T01–T25 + file đã sửa (`diag-remediate-v11/py3.14` & `py3.11`, tổng thời gian `testcase` theo file), 3. Lens Table (Audited on Both Repaired and New Surface), Fix Note · Re-review SP3-0 Vòng 7 (R7-01..R7-02), R7-01 · P2 · Tách bạch `revision_epoch` bất biến, `store/restore_epoch.json` và `policy.trust_generation` trong fixture DR, R7-02 · P2 · Tách bạch đếm lượt đọc CAS ở nhánh/holder skill khỏi đường dựng handoff L0 của SP2, C5 — Unwired startup activation reconciliation & incomplete `skill_activation_grants` authority fences (+183 more)

### Community 32 - "._locked"
Cohesion: 0.07
Nodes (13): default_outbox_dir_renamer(), default_outbox_file_lock(), default_outbox_permissions(), OutboxFileLockPort, register_outbox_dir_renamer(), enqueue_fallback_gap(), _pending_gap_stamp(), parse_verified_outbox_frame() (+5 more)

### Community 33 - "Path"
Cohesion: 0.09
Nodes (35): ensure_no_links_in_tree(), tighten_data_root_permissions(), _clean_subtree(), _patch_scandir_entry_stat(), _reparse_file_stat(), _subtree(), test_r7_adapter_problems_survives_vanish_and_recreate(), test_r7_control_existing_not_found_with_denied_lstat_still_fails_closed() (+27 more)

### Community 34 - "FakeClock"
Cohesion: 0.01
Nodes (211): ContinuityWorkerCoordinator, _parse_iso_utc(), usage_descriptor(), UsageRecord, WorkerCommand, WorkerCompleted, WorkerFailed, WorkerUsage (+203 more)

### Community 35 - "is_managed_group"
Cohesion: 0.15
Nodes (8): _argv_runs_hook(), is_managed_group(), is_managed_handler(), _tokens(), test_a_command_that_only_mentions_the_hook_module_is_not_managed(), _hook_strings(), _mut_json(), _fn()

### Community 36 - "JobService"
Cohesion: 0.05
Nodes (21): Bản đồ file và phụ thuộc, _conflict(), _invalid(), JobService, cancel(), complete(), reserve_invocation(), _resolve_claimed_spec() (+13 more)

### Community 37 - "test_native_hook_config_schema.py"
Cohesion: 0.27
Nodes (17): _checkout(), _expected_argv(), _legacy_applied_claude(), _legacy_object(), _preview(), test_a_checkout_bootstrapped_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_codex_checkout_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_drifted_legacy_claude_bootstrap_is_a_conflict() (+9 more)

### Community 38 - "stat"
Cohesion: 0.04
Nodes (75): 1. Fix Notes Đầy Đủ Theo 11 Thấu Kính (`skills/review-lens/SKILL.md`), 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding SP2-1D20C1C-P2 (P2): Bỏ Qua Kiểm Tra Quyền Thư Mục Đích Xuất Hiện Sau `_scan_outbox` (`outbox.py:428-436`), Finding SP2-V10-01 (P1): Khôi phục oracle near-deadline `100 ms` & kiểm PID thiếu/mất (`test_kernel_native_receipt_contract.py:5683`), Finding SP2-V10-01 & SP2-V10-02 & SP2-V10-03 (Khép Biên Bản Thẩm Định v10 `f5eab59`), Finding V4 & W1 (P1): `hook_entry.py` Atomic Append & Bug-Proof Testing (+67 more)

### Community 39 - "_policy_approvals.py"
Cohesion: 0.03
Nodes (64): _check_premeta_policy(), _count(), canonical_utc(), Layer2State, RecoveryGrant, SignerEnrollment, ApplyTurnIntent, active_signers() (+56 more)

### Community 40 - "continuity.py"
Cohesion: 0.03
Nodes (36): sweep_legacy_continuity_copies(), probe_sp2_store_readonly(), advance_producer_watermark(), evaluate_session_liveness(), _parse_iso_utc(), execute_continuity_refresh_payload(), _extract_command_text(), _extract_edited_file_paths() (+28 more)

### Community 41 - "test_signer_and_layer2_authority.py"
Cohesion: 0.14
Nodes (29): Review Focus, ctx(), Ctx, _expect(), _intent_count(), _issue(), _KilledBetweenWrites, _layer2() (+21 more)

### Community 42 - "early_policy_backup"
Cohesion: 0.21
Nodes (16): assert_refused_without_replacement(), early_policy_backup(), lose_brain_db(), marker(), publish_with_a_ledger_only_entry(), restore(), store_db_files(), test_a_crashed_policy_restore_keeps_the_signal() (+8 more)

### Community 43 - "run_gate"
Cohesion: 0.04
Nodes (64): SP2-5 · Adapter Claude Code & Codex, xác minh lớp 2 (`NativeHostReceipt`) và diễn tập M1, _aggregate_main(), _check_suite_attrs(), _ConfinedDir, _Evidence, EvidenceDirError, _GateIoStatusBlock, _GateIoStatusUnion (+56 more)

### Community 44 - "test_r55_pinned_file_permission_helpers"
Cohesion: 0.16
Nodes (7): test_r34_04_posix_ensure_dir_on_volume_fstat_oserror_maps_to_brain_error_and_closes_fds(), _fake_close(), _fake_fstat(), _fake_mkdir(), _fake_open(), test_r55_pinned_file_permission_helpers(), _probe_move_before_set()

### Community 45 - "KernelBridge"
Cohesion: 0.03
Nodes (68): SubmittedKernelRequest, KernelBridge, StrictKernelStore, _arbiter_test_config(), clock(), _count_rows(), _CountingMonotonicClock, DedicatedOwnerHarness (+60 more)

### Community 46 - "KernelTx"
Cohesion: 0.05
Nodes (46): admit_client_sources(), admit_source_snapshot(), _commit_delivery(), commit_new_labeled_delivery(), _deadline(), aggregate_delivery_fields(), AggregatedField, append_field_lineage_by_digest() (+38 more)

### Community 47 - "enqueue_job"
Cohesion: 0.11
Nodes (31): JobOutcome, _entries(), _expect(), _fail_retry(), _holds(), _invocation(), _job_row(), _lease() (+23 more)

### Community 48 - "test_kernel_native_receipt_contract.py"
Cohesion: 0.05
Nodes (64): 1. Quy tắc xin phép D8 trước khi chạm host thật, 2. Bảng Q4 · Tách biệt kết quả lịch sử T0 và verdict Task 9, 3. Quy trình chuẩn bị môi trường owner và preflight trước probe, 4. Các bước chạy kiểm chứng trên từng host được duyệt (D2 + D3), Checklist kiểm chứng kết nối native · SP1 đợt 2 (Task 9), D · T9 chuẩn bị fixture, native sau gate T8, _build_wheel_probe_and_obs(), _encode_jsonl() (+56 more)

### Community 49 - "canonical_json"
Cohesion: 0.02
Nodes (130): 1. P1 (I8) — Canonical Default Handoff `artifact_kind` & `k=1` Outlier Verification (`wire.py`, `idempotency.py`), 1. P1 (I8) — Explicit Handoff `artifact_kind` Preservation Across Normalization, Pre-Queue Admission, and Legacy HMAC Verification, SP2-1 · Hợp đồng `mcp-tools-v2`, handshake `schema_digest` và kênh wire nội bộ, build_wire_privacy_sample(), _corpus(), _dispatch(), evaluate_shallow_health(), dispatch() (+122 more)

### Community 50 - "os_adapters"
Cohesion: 0.04
Nodes (98): os_adapters(), LockState, os_(), os_(), _reserve(), test_f5_monthly_period_cap_accumulates_across_days_and_resets_next_month(), os_(), backup_with_a_later_live_blob() (+90 more)

### Community 51 - "privacy.py"
Cohesion: 0.05
Nodes (40): _compile_policy(), _CompiledPolicy, _count_elements(), _entropy(), _sensitive_key(), _entropy_weights(), _entropy_weights_table(), _exact_json_bytes() (+32 more)

### Community 52 - "DaemonDoctorRunner"
Cohesion: 0.04
Nodes (16): _CompletedDoctorProbe, parse_doctor_payload(), resolve_store_owner(), DaemonDoctorRunner, _due(), finish_report(), prepare_report(), rebind_after_restore() (+8 more)

### Community 53 - "doctor_entry.py"
Cohesion: 0.06
Nodes (40): _discard_stage(), _missing_error(), publish_new_owner_file(), _read_checked_file_bytes(), read_client_ca(), read_client_credential(), read_client_endpoint(), read_client_profile() (+32 more)

### Community 54 - "CallResult"
Cohesion: 0.02
Nodes (23): OperatorHandle, KernelDeadlineCoordinator, _coerce_scope_key(), _deliver_settled(), enter_commit(), invoke_response_callback(), make_checked_error(), _make_response_thunk() (+15 more)

### Community 55 - "test_gate_receipt.py"
Cohesion: 0.04
Nodes (70): Fix note · `SP2-958A683-P2` (Loại bỏ prefilter substring thô trước `ast.parse` ở các oracle kiểm tra AST), Task 17: Gate và receipt, build_receipt(), default_pytest_shards(), _estimated_file_cost_ms(), InterpreterInfo, parse_collected(), partition_files() (+62 more)

### Community 56 - "test_t8_review_p01_r3_spellings.py"
Cohesion: 0.07
Nodes (46): _check(), _policy(), test_n01_r2_edge_token_has_the_exact_outcome(), test_n01_r2_edge_token_matches_the_reference_under_every_wrapper_combination(), test_n01_r2_fixture_agrees_with_the_reference(), test_n03_twin_fixtures_agree_with_the_reference(), _apply(), _policy() (+38 more)

### Community 57 - "ProducerCaptureGap"
Cohesion: 0.04
Nodes (44): Capture Outbox và Ingest (`SP2-2`), SP2-2 · Envelope `Event`, privacy filter trước ghi bền, hàng đợi outbox và ACK, CaptureIngestService, drain_outbox(), _merge_acks(), partition_pending_for_batch(), should_evict_outbox_entry(), CapturePrivacyGate (+36 more)

### Community 58 - "test_kernel_lineage.py"
Cohesion: 0.08
Nodes (21): D6. Privacy và lineage trước khi mở đường ghi, evaluate_egress_eligibility(), lineage_field(), redact_lineaged_field(), LineagedField, SnapshotDescriptor, SourceRestrictionPort, _Policy (+13 more)

### Community 59 - "KernelRecord"
Cohesion: 0.08
Nodes (27): lease(), prune(), start(), _lease_meta(), _not_found(), complete(), reserve(), settle_usage() (+19 more)

### Community 60 - "test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses"
Cohesion: 0.05
Nodes (9): _hold_owner(), test_burst_start_failure_with_blocking_standby_callback_still_settles_sibling_futures_before_callback_release(), _stop_1(), _stop_2(), test_multiple_done_callbacks_on_same_cancelled_future_run_sequentially_while_sibling_future_progresses(), _run_case(), _on_internal_done(), test_stop_callers_never_run_callbacks_inline_when_owner_closes_notifier_before_handoff_submit() (+1 more)

### Community 61 - "PrivacyFilter"
Cohesion: 0.06
Nodes (55): 1. Invariant, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 2 (P1) — `prepare_task` Privacy Filtering on `description` Before Goal Blob Staging, Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission, build_privacy_corpus_sample(), build_unclosed_private_tail_sample(), _local_privacy(), PrivacyFilter (+47 more)

### Community 62 - "KernelPolicyPort"
Cohesion: 0.06
Nodes (12): Finding A — Task Scope Resolution on C5 ReadAck (`record_projected_read_acks`), 1. Invariant, _allocate_distinct_ack_id(), ProjectedReadAck, record_projected_read_acks(), record_read_acks(), _TaskScopeReader, ArtifactReadAck (+4 more)

### Community 63 - ".test_shutdown_drains_with_one_grace_and_closes_transport"
Cohesion: 0.09
Nodes (3): mock_fail_start(), mock_server_init(), _stop_on_ready()

### Community 64 - "test_i4_r3_remediation.py"
Cohesion: 0.07
Nodes (38): _apply_dh_variant(), _assert_no_rotation_write(), _CountingSupervisor, _data(), _Env, _Gate, _inject(), _install_block() (+30 more)

### Community 65 - "OwnerSession"
Cohesion: 0.04
Nodes (17): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal-P2 (P2): Oracle Cutoff Chung Cho Shutdown Daemon (`test_kernel_daemon.py:5223`), AsyncThunkNotifier, collect_deferred_callbacks(), dispatch_async_thunks(), noop_thunk() (+9 more)

### Community 66 - "_observe_raw_file_io"
Cohesion: 0.04
Nodes (58): _all_pin_probes_blocked(), _dispatch_raw_io_audit(), _extract_nt_object_name(), _fd_final_path(), _is_confined_posix_leaf_open(), _observe_raw_file_io(), _audit_cb(), _maybe_wrap_stream() (+50 more)

### Community 67 - "Store"
Cohesion: 0.06
Nodes (62): CAS, Ledger, encode_proposal(), Store, _reading(), _read_all_idempotency_rows(), _read_c4_hwm(), _assert_no_replay_or_business_side_effects() (+54 more)

### Community 68 - "test_i4_vanished_entry_walk.py"
Cohesion: 0.08
Nodes (38): fresh_report_matches_live_state(), _clean_tree(), _deny(), _DenyLstat, _matches(), _not_found_then_deny_lookup(), _patch_get_security(), wrapper() (+30 more)

### Community 69 - "revision_conflict"
Cohesion: 0.12
Nodes (27): check_clean_text(), digest_json_value(), invalid_config(), revision_conflict(), _current_part(), _event_list(), extract_hook_groups(), _is_legacy_object() (+19 more)

### Community 70 - "SkillStore"
Cohesion: 0.09
Nodes (20): Cập nhật tham chiếu SP2-5, Fix Note · Re-review SP3-0 Vòng 2 (R2-01..R2-05), R2-02 · P2 · Đọc lại revision còn tồn tại trong snapshot theo `revision_epoch` lúc commit, R2-03 · P2 · Oracle O5 chỉ dùng lesson `active` và tính ngân sách theo payload L0 thực tế, R2-04 · P1 · Phục hồi `skill_activate` kiểm quyền hiện hành và phân biệt đã commit, R2-05 · P2 · Pin trong fixture dùng `SkillRef` đầy đủ kèm ca khác epoch, C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of`, C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths (+12 more)

### Community 71 - "test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation"
Cohesion: 0.06
Nodes (51): CaptureDoctorSnapshot, CaptureHarnessDoctorStatus, OutboxReplayResult, _bg(), _on_ready(), _StubOutboxReplay, _run_srv(), _assert_surface_shape() (+43 more)

### Community 72 - "ContentStore"
Cohesion: 0.07
Nodes (6): F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7), active_held_digests(), ContentStore, _meta_text(), read_held_blob_or_none(), _verify_enforced()

### Community 73 - "open_runtime"
Cohesion: 0.04
Nodes (101): Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2), Bảo đảm của chính ma trận, Hai điều ghi rõ, Handoff commit và C5 response flush (`SP2-4`), Job, accounting và revoke (SP1 đợt 2, Task 8.3), Policy và kho, Restore bước 7 và drain (SP1 đợt 3, I3-4), Restore kho (+93 more)

### Community 74 - "test_durable.py"
Cohesion: 0.07
Nodes (57): full_fsync(), DurabilityTier, DurablePublisher, assert_io_error(), directory_fd_from_a_file(), fail_full_fsync(), full_fsync(), file_fd() (+49 more)

### Community 75 - "JobRecord"
Cohesion: 0.11
Nodes (13): InvocationRecord, InvocationState, JobRecord, _accounting_state(), _bounded(), _decoded(), _epoch(), _invocation() (+5 more)

### Community 76 - "process_started_at_for_pid"
Cohesion: 0.08
Nodes (23): test_utc_now_z_aligned_with_process_creation_clock_and_sub_millisecond_progression(), test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline(), _gated_lookup(), _lookup_future_for_tid(), _orig_worker(), _recording_write_json(), _slow_120ms(), _drain_owner_events() (+15 more)

### Community 77 - "test_sp2_5_production_wiring.py"
Cohesion: 0.04
Nodes (77): reconcile_harness_layer2_in_policy(), reconcile_live_layer2_all(), CaptureBatchCommand, os_(), _loop(), test_a_host_version_change_after_the_latest_doctor_run_shows_in_deep_health(), _deep(), test_a_layer2_config_change_after_the_latest_doctor_run_shows_in_deep_health() (+69 more)

### Community 78 - "test_i4_r7_leased_payload_settlement.py"
Cohesion: 0.08
Nodes (30): retry_backoff(), serve_and_finalize(), _break_payload(), _doctor_payload(), _durable(), _failing_blob_open(), _lease_and_resolve(), _row() (+22 more)

### Community 79 - "_settle_scenario"
Cohesion: 0.09
Nodes (22): _fault_claim_read(), test_r10_lost_start_ack_with_one_transient_reconciliation_read(), test_r10_lost_start_ack_with_permanent_payload_loss_settles_in_same_epoch(), test_r10_lost_terminal_ack_with_unavailable_reconciliation_wakes_waiter(), arm(), _assert_settled_failed_and_next_runs(), _break_payload(), _err_code() (+14 more)

### Community 80 - "test_owner_driver_non_release_error_quiesced_and_timeout_logging"
Cohesion: 0.06
Nodes (16): 2. Sibling sweep, _hold_lookup_before_reply(), _event_for(), _held_best_effort(), _held_release(), _tracked_lookup(), _wait_for_sock_lookup(), test_owner_driver_non_release_error_quiesced_and_timeout_logging() (+8 more)

### Community 81 - "test_kernel_receipts.py"
Cohesion: 0.15
Nodes (25): Task 8 · Fault injection và full gate, ack(), artifact_args(), call(), code(), digest_pairs(), ok(), outcome_args() (+17 more)

### Community 82 - "_owner_loop_queue.py"
Cohesion: 0.08
Nodes (18): DeferredCallbackFuture, _invoke_user_cb(), is_collecting_deferred_callbacks(), _make_future_cbs_thunk(), _run(), safe_cancel(), safe_set_exception(), safe_set_result() (+10 more)

### Community 83 - "permissions.py"
Cohesion: 0.09
Nodes (19): Task 4: Quyền owner-only và đồng hồ, _permission_guard(), _allowed_aces(), _ancestors(), _current_user_sid(), _decode_allowed_aces(), _inspect_error(), owned_by_current_user() (+11 more)

### Community 84 - "WriterLease"
Cohesion: 0.04
Nodes (67): C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass, 5. P3 (I9) — Align `sp3-restore-and-crash-matrix.md:49` with `sp1-crash-table.md:214` on `READY` Creation Timing (`sp3-restore-and-crash-matrix.md`), Task 14: Hoán đổi, phục hồi dưới lease, restore kho và restore policy, Hợp đồng dùng chung xuyên suốt `I3-1`..`I3-5`, build_worker_db_snapshot(), publish_endpoint(), remove_own_endpoint(), check_endpoint_entries_under_lease() (+59 more)

### Community 85 - "test_t9_client_sighting.py"
Cohesion: 0.08
Nodes (40): _closure_fn(), _conn_state(), hooks(), _make_fake_iphlpapi(), _make_fake_proc(), _next_tick(), _patch_libproc_cdll(), _safe_identity_hooks() (+32 more)

### Community 86 - "normalize_call"
Cohesion: 0.14
Nodes (41): Task 4 · Dispatch, idempotency và deadline state machine, Thứ tự thực hiện 4a–4c, compute_request_hmac(), _auth_for(), _count_rows(), _ctx_for(), _desc(), _expect_err() (+33 more)

### Community 87 - "schema.py"
Cohesion: 0.13
Nodes (35): connect(), checkpoint_and_remove_wal(), make_db_with_meta(), pragma(), read_unchanged(), snapshot(), test_connect_rejects_when_wal_does_not_take_effect(), test_connection_pragmas() (+27 more)

### Community 88 - "test_i2_close_01_wire_replay.py"
Cohesion: 0.11
Nodes (28): _validate_envelope(), _expect_ok_prepare(), _admit_q(), _assert_replay_and_conflicts(), _assert_size_cap_rejected(), _call_at_bytes(), _ctx(), _envelope_at_bytes() (+20 more)

### Community 89 - "test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises"
Cohesion: 0.06
Nodes (46): build_perf_receipt(), evaluate_cold_client_probe(), evaluate_privacy_probe(), evaluate_warm_prepare_probe(), main(), _measure(), nearest_rank_percentile(), perf_receipt_name() (+38 more)

### Community 90 - "BoundedJsonWorker"
Cohesion: 0.09
Nodes (5): BoundedJsonWorker, _terminate(), WorkerFailure, _Probe, _spawn()

### Community 91 - "Runtime"
Cohesion: 0.15
Nodes (48): Task 3 · Workspace identity, privacy và lineage, resolve_binding(), resolve_task_binding(), _live_layer2_degraded(), WorkspaceSelector, Runtime, StoreWorkspaceMirror, dan() (+40 more)

### Community 92 - "Path"
Cohesion: 0.10
Nodes (30): _build_event(), _build_policy_restore(), _build_quarantined_event(), _build_restore(), _build_runtime(), capture(), check_epoch(), check_event_held() (+22 more)

### Community 93 - "ErrorCode"
Cohesion: 0.05
Nodes (41): FramedReader, _has_forbidden_ctl(), HttpFramingError, _remaining_seconds(), RequestHead, ResponseHead, _validate_framed_headers(), _validate_header_line() (+33 more)

### Community 94 - "test_remediation_i2_t3_lineage.py"
Cohesion: 0.13
Nodes (43): binding_identity_digest(), binding_lineage_ref(), field_path_digest(), KernelWorkspaceStore, StoreSourceRestrictions, partial(), _artifact(), _assert_structural_uniqueness() (+35 more)

### Community 95 - "StoreProposalAdapter"
Cohesion: 0.14
Nodes (14): _decode_acl_chunks(), decode_journal(), _decode_legacy_missing_hold(), decode_manifest(), _encode_acl_chunks(), encode_journal(), _encode_journal_file(), encode_manifest() (+6 more)

### Community 96 - "Path"
Cohesion: 0.10
Nodes (22): _assert_traced_durability_pragmas(), _build_uncheckpointed_wal_root(), _find_snapshot_connection(), _install_sqlite_tracer(), tracing_connect(), _make_probe_apply(), _make_traits(), _open_connections_by_path() (+14 more)

### Community 97 - "LoopbackTransportError"
Cohesion: 0.08
Nodes (22): LoopbackTransportError, _prepare_capture_request(), _prepare_post_payload(), main(), _parse_status_profile_arg(), read_status(), _extract_mcp_tool_envelope(), _http_response() (+14 more)

### Community 99 - "test_capture_envelope_and_privacy.py"
Cohesion: 0.05
Nodes (51): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W4 (P3): Khóa Schema Dict Seed Outbox (`test_capture_envelope_and_privacy.py:991`), CaptureEventRecord, _base_event_dict(), _base_gap_dict(), _clean_hook_env() (+43 more)

### Community 100 - "Inc2ChildProcess"
Cohesion: 0.10
Nodes (6): test_t9_r05_inc2_child_argv_optout_and_posix_cleanup_boundaries(), test_t9_r05_inc2_child_suspended_spawn_and_early_launcher_exit_cleanup(), ChildOutcome, Inc2ChildProcess, test_posix_cleanup_cannot_signal_unowned_inner_process(), test_posix_cleanup_verifies_its_direct_child()

### Community 101 - "test_remediation_c01_wal_admission.py"
Cohesion: 0.16
Nodes (21): assert_refused_without_replacement(), lose_brain_db(), main_file_only(), published_store_without_marker(), recovered(), test_an_intent_committed_only_in_the_policy_wal_blocks_a_lost_main_db(), test_the_published_marker_committed_only_in_the_policy_wal_blocks_a_lost_main_db(), commit_in_wal_then_crash() (+13 more)

### Community 102 - "harness/_common.py"
Cohesion: 0.14
Nodes (13): 11-Lens Self-Audit, adapt_harness_event(), AdaptedCaptureEvent, _digest_field(), extract_recipient_profile(), HarnessConfigInspection, _has_unsafe_segment(), _is_link_or_reparse() (+5 more)

### Community 103 - "test_kernel_privacy.py"
Cohesion: 0.08
Nodes (47): project_manual_submission(), _apply(), _assert_no_canary(), _assert_safe_error(), _StepClock, test_acronym_and_digit_word_boundaries_split_sensitive_keys(), test_adversarial_inputs_stay_within_local_budget(), test_aws_access_key_id_is_redacted() (+39 more)

### Community 104 - "test_t8_closure_privacy.py"
Cohesion: 0.09
Nodes (40): _boundary_us(), _check_near_misses(), _check_patterns_redacted(), _components(), _concrete_component(), _corpus(), _entropy_failures(), _filtered() (+32 more)

### Community 105 - "verify_backup"
Cohesion: 0.06
Nodes (44): copy_blobs(), create_maintenance_backup(), _fail(), _has_table(), _high_water(), _integrity(), _new_backup_dir(), new_directory() (+36 more)

### Community 106 - "test_cas_gc.py"
Cohesion: 0.11
Nodes (22): Task 10: GC của CAS, GcReport, blob_file(), _Busy, gc_once_before_first_hold(), GcRace, hold(), store() (+14 more)

### Community 107 - "run_gate_with_real_preflight"
Cohesion: 0.13
Nodes (16): assert_ancestor_problem_is_a_reason(), fake_token_api(), windll(), FakeAdvapi32, _Function, independent_app_container_query(), insecure_parent(), problems() (+8 more)

### Community 108 - "perform_socket_readiness_probe"
Cohesion: 0.40
Nodes (3): _extract_host_header(), _wrapped_write_all(), perform_socket_readiness_probe()

### Community 109 - "ProjectionHandler"
Cohesion: 0.10
Nodes (12): check_history(), live_prefix(), ProjectionHandler, rebuild_prefix(), kernel_proposal_extensions(), _create_live_tables(), _create_tables(), _objects() (+4 more)

### Community 110 - "Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan"
Cohesion: 0.04
Nodes (48): 2. Kết Quả Cân Chỉnh Task 5 (`scripts/gate.py` `_HEAVY_FILE_COST_MS`), 3. Đối Chiếu T01–T50 và Bảng Nghiệm Thu A1–A7 (Số Liệu Thật `claude-r11-diag` -> `diag-remediate-v11`), 4. Kết Quả Gate Đã Đo Trên `5ee4f35` Và Bước Nghiệm Thu Sau Vá W3, Báo Cáo Khắc Phục Kiểm Tra Độc Lập & Đo Lường Thực Tế (`remediate-runtime-opt`), Bước tiếp theo ngay sau commit vá AST prefilter:, Kết quả 4 lượt gate trên commit sạch `4f5138c` (`final-remediate-gate-v7`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `5ee4f35` (`final-remediate-gate-v6`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `b289f87` (`final-remediate-gate-v8`, cache wheel lạnh, `--shards 6`): (+40 more)

### Community 111 - "LoopbackServer"
Cohesion: 0.07
Nodes (14): 1. Invariant, 3. Lens table, Finding Reseal2-P2a (P2): Vòng Đời Kết Nối Trong Ca Đối Chứng Lookup PID (`test_kernel_native_receipt_contract.py`), _abandon_reply_future(), _accept_loop(), _conn_worker(), _handle_capture_batch(), _reject_non_mcp_tool_token() (+6 more)

### Community 112 - "test_remediation_c08_gate_environment.py"
Cohesion: 0.09
Nodes (31): acceptance_paths(), assess_environment(), collect_environment(), assess(), EnvironmentFacts, facts(), FakeProbe, gate_with_environment() (+23 more)

### Community 113 - "Clock"
Cohesion: 0.02
Nodes (78): Kỹ năng, kiểm duyệt và kích hoạt (`SP3-3`), I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage, C3 — `l1_ref` Quarantine Gaps Across Selection, Search, Delivery, Read, Pin & Restore, I2 — Non-Atomic Grant Open & DR Lock Reconciliation Leaving Stranded Active Grants, Important #2 (I1/I2) — Unified Repo Policy Enforcement Across Online Activation and Recovery, Important #3 (`reject_skill_op`) — Durable Grant & Crash Recovery for Proposal Rejection, Important Findings, 2. Critical #2 (Rejection Grant Fence) — Explicit `grant_action` Discriminator (`POLICY_V10`) (+70 more)

### Community 114 - "_policy_accounting.py"
Cohesion: 0.10
Nodes (15): require_decimal(), accounting_schema_ready(), AccountingInvocationRecord, AccountingLockRecord, canonical_decimal(), _committed_sum(), _decode_inv(), _decode_lock() (+7 more)

### Community 116 - "test_remediation_c08_r6_root_itself.py"
Cohesion: 0.15
Nodes (23): test_a_trusted_shared_root_below_a_linked_ancestor_remains_accepted(), test_an_absent_root_below_a_regular_file_is_not_accepted(), test_an_ordinary_vietnamese_space_path_remains_accepted(), test_forbidden_windows_raw_syntax_is_not_admitted(), environment_of(), grant(), path_entry(), reasons_naming() (+15 more)

### Community 117 - "Scope"
Cohesion: 0.02
Nodes (52): Kernel daemon, offline migrate và đường request (SP1 đợt 2, Task 8.1–8.2), 2. Sibling Sweep, child(), filtered(), observe(), _positive(), KernelToolDomain, PreparedEffect (+44 more)

### Community 118 - "_drive"
Cohesion: 0.07
Nodes (21): _assert_no_ok_sample_with_foreign_span(), _Clock, _drive(), _foreign(), _full(), _Harness, _run_on(), test_r5_failed_response_never_yields_an_ok_sample_under_overlap() (+13 more)

### Community 119 - "_run_restore_store"
Cohesion: 0.33
Nodes (9): _adapters_for(), main(), _mark(), _process_start(), _run_restore_store(), _run_serve_recover(), _on_ready(), _run_serve_recover_stop() (+1 more)

### Community 120 - "test_outbox_slot_ownership.py"
Cohesion: 0.10
Nodes (19): _ev_ack(), _fallback(), _frames(), _gap_ack(), _kinds(), test_adopting_a_pending_gap_runs_the_replay_durability_barrier(), test_direct_event_respects_slot_owner_and_owner_may_complete(), test_fallback_adopts_a_pending_gap_an_earlier_binary_wrote_for_the_slot() (+11 more)

### Community 121 - "test_t9_libproc_client_pid.py"
Cohesion: 0.10
Nodes (23): _client(), _fake_proc(), readlink(), _FakeLibproc, _fdinfo(), _lookup(), _lsof(), _on() (+15 more)

### Community 122 - "Path"
Cohesion: 0.10
Nodes (36): assert_refused_attempt(), budget_reason(), clean_environment(), cli_or_fail(), ClockRunner, gate_cli(), gate_run(), load_attempt() (+28 more)

### Community 123 - "test_win32_job_object_lifecycle_and_non_win32_graceful_noop"
Cohesion: 0.04
Nodes (38): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W3 & Rereview P2 (P2): Oracle Kill Tiến Trình, Job Object & Process Group (`test_gate_receipt.py`), _kill_tree(), _ProcessCleanupError, run(), _win32_assign_job() (+30 more)

### Community 124 - "_handoff_schema.py"
Cohesion: 0.15
Nodes (12): 11-Lens Table (Whole SP2-4 Change), Defect Classes Caught & Fixed During Integration and Audit, Evidence Receipts (Outside Repo Tree), Finding C — Fail-Closed Store v8 Upgrade Guard (`apply_handoff_store_v8`), Request for Independent Reviewer, SP2-4 Pre-Review Note (11-Lens Self-Audit), apply_handoff_store_v8(), _definitions_by_table() (+4 more)

### Community 125 - "submit_episode"
Cohesion: 0.04
Nodes (46): 1. Phạm vi SP1 đợt 2 và phần chuyển giao, Không thuộc SP1 đợt 2 (hoãn đúng theo D1–D8 và spec §20), 3.6 Đặc tả Schema Wire Canonical `mcp-tools-v2.json` cho SP3-1 (`proposed_pending_review`), Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện, R3-04 · P2 · Khóa schema hai nhánh rời cho `ReadAckInput` và bắt buộc `artifact_digest` cho skill, R4-02 · P2 · Server chọn contract `ReadAck` theo `attempt.artifact_kind` đã lưu, R4-02 · P2 · ReadAck cần chọn contract theo loại receipt lưu trên server, M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note (+38 more)

### Community 126 - "test_outbox_durability_and_limits.py"
Cohesion: 0.06
Nodes (28): _clean_env(), _mk_event(), _mk_gap(), test_ack_is_durable_and_unknown_sequences_are_safe(), test_enqueue_and_read_pending_are_detached_from_caller_mutation(), test_enqueue_rejects_non_record_objects(), test_enqueue_survives_immediate_os_exit_after_commit(), test_outbox_100mb_default_smaller_cap_enospc_and_space_reclaim() (+20 more)

### Community 127 - "PermissionGuard"
Cohesion: 0.17
Nodes (23): PermissionGuard, guard(), secured_file(), test_ancestor_with_only_add_file_for_users_is_accepted(), test_ancestor_with_takeover_right_for_users_is_reported(), test_everyone_ace_is_reported(), test_fake_clock_advances_and_sets(), test_foreign_owned_ancestor_with_safe_looking_dacl_is_reported() (+15 more)

### Community 128 - "FakeClock"
Cohesion: 0.05
Nodes (86): Backup, prune_backups(), _rename(), default_expiry(), expire_due(), ExpiryReport, RetentionPolicy, Env (+78 more)

### Community 129 - "_run_migrate_child"
Cohesion: 0.26
Nodes (7): _child_main(), _current_win32_creation_ticks(), _emit(), _run_migrate_child(), _after_policy_step(), _run_serve_child(), _on_ready()

### Community 130 - "test_sp2_5_production_wiring.py"
Cohesion: 0.01
Nodes (177): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V1 (P1): Cache Wheel Session-Scoped & Khóa Nội Dung, Global Constraints, Kỹ thuật được phép (chọn theo từng file), Task 2: Tối ưu từng file theo bảng mục tiêu, valid_initialize_frame() (+169 more)

### Community 131 - "run_hook"
Cohesion: 0.08
Nodes (25): Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`), _hard_exit(), main(), _body(), _log(), _make_spool(), run_hook(), _setup() (+17 more)

### Community 132 - "bootstrap_entry.py"
Cohesion: 0.36
Nodes (6): _is_abs(), main(), _parse_args(), _ParsedBootstrapCli, run_bootstrap_cli(), call_operator_from_profile()

### Community 133 - "_skill_restore.py"
Cohesion: 0.09
Nodes (20): 3. Danh mục Crashpoint thực thi SP3-2 / SP3-3 (đồng bộ `docs/design/sp1-crash-table.md`), 3.1 Giới hạn kích thước UTF-8 và cấu trúc skill (`proposed_pending_review`), 3.3 Phân loại rủi ro cao: script, file thực thi và lệnh tham chiếu gián tiếp (§8.6, ca 81 — `proposed_pending_review`), 3.4 Quy tắc nhóm skill, biến thể và gộp trùng (`proposed_pending_review` + `provisional_pending_o11`), 3.5 Quy tắc `SkillPin`, `adopt` và vòng đời dấu mất pin (§8.8, ca 84, 96, 99 — `spec_locked` + `proposed_pending_review`), 3.7 Luật phát hiện nội dung riêng của dự án (§8.7, ca 85 — `proposed_pending_review`), 3.8 Tham số Bộ chọn Local & O5 (§9, O5 — `spec_locked` + `provisional_pending_o11`), 3. Đề xuất khóa quyết định §19 (SP3-0 mục 5) (+12 more)

### Community 134 - "_grant_wide_access"
Cohesion: 0.15
Nodes (16): _grant_wide_access(), _plant_squatter_hook(), _plant_once(), racing_mkdir(), racing_os_mkdir(), racing_rename(), racing_rename_dir(), racing_replace() (+8 more)

### Community 135 - "SupervisorRestartResult"
Cohesion: 0.39
Nodes (3): SupervisorRestartResult, _StubSupervisorControl, _StubSupervisorControl

### Community 136 - "test_privacy_canary_absent_from_durable_and_observed_outputs"
Cohesion: 0.10
Nodes (29): _artifact(), _binding(), _call_idempotent_with_uncertain_retry(), _canary_evidence(), CapturedMcpSession, _error(), _evidence(), _external_connections() (+21 more)

### Community 137 - "storage/jobs.py"
Cohesion: 0.13
Nodes (18): _apply_provider_settled(), _corrupt(), _int(), JobsProjection, _meta(), _one_row(), _opt_int(), _opt_text() (+10 more)

### Community 138 - "test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy"
Cohesion: 0.12
Nodes (27): OperatorRequest, parse_operator_body(), _arm_run_owner_spy(), _count_nonces(), _enroll_body(), _envelope(), _error_code(), _hold_owner() (+19 more)

### Community 139 - "Runbook · `brain doctor`"
Cohesion: 0.22
Nodes (8): 1. Chế độ chạy, 2. Đọc báo cáo, 3. Thao tác sửa an toàn, 4. Chạy nền, 5. Xử lý sự cố, 6. Bằng chứng nghiệm thu, Mẫu output đã lọc (`brain doctor --config <ABS> --json`), Runbook · `brain doctor`

### Community 140 - "test_t8_review_p01_n01_linear.py"
Cohesion: 0.17
Nodes (16): _corpus(), _filter(), _long_hit(), _long_miss(), _policy(), _short_twin(), test_n01_n1_64_kib_text_of_many_wrapped_tokens_is_fast(), test_n01_n1_long_fixtures_are_on_the_right_side_of_the_reference() (+8 more)

### Community 141 - "test_t8_review_w01_private_equivalence.py"
Cohesion: 0.11
Nodes (27): _blank(), _corpus(), _filtered(), _marker(), _new_phase(), _old(), _old_private(), _OldReject (+19 more)

### Community 142 - "require_aware_utc"
Cohesion: 0.06
Nodes (26): resolve(), _snapshot_readable(), historical_codes(), _live_only(), render_deep_health(), _require_stored_health_result(), _check_tls_utc_window(), _doc_scope_matches() (+18 more)

### Community 143 - "test_remediation_i2_t4a.py"
Cohesion: 0.15
Nodes (24): _auth_for(), _build_r02_plan(), _clone_closed_data_root(), _ctx_for(), _desc(), _expect_err(), _expect_ok(), FakeObserver (+16 more)

### Community 144 - "storage/skills.py"
Cohesion: 0.09
Nodes (26): I3 — Missing Transactional CAS Closure Verification Before Head Flip, I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub, 7. Important #5 (I10) — Lossless Partial `skill_patch` via `sections_json`, compute_snapshot_skill_coverage_digest(), list_active_candidates_sql(), read_delivered_skill_items_sql(), decode_head_row(), decode_revision_row() (+18 more)

### Community 145 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.13
Nodes (27): test_p01_r2_glob_edge_near_miss_stays_with_a_blocked_twin(), test_p01_r2_glob_edge_pattern_is_enforced_next_to_the_shipped_defaults(), test_p01_r2_glob_edge_pattern_is_enforced_under_every_wrapper_combination(), test_p01_r2_glob_edge_token_is_redacted_and_keeps_the_other_wrappers(), test_p01_r2_glob_edges_need_a_kept_wrapper_character(), _apply(), _check(), _components() (+19 more)

### Community 146 - "Super-brain2: thiết kế hệ thống tổng thể"
Cohesion: 0.05
Nodes (38): 10. Context L0/L1/L2, 11.1 Mô hình 8 thành phần (từ harness2), 11.2 Review và apply, 11.3 Cổng duyệt ba lớp (Q18), 11.4 Đánh giá sau khi áp dụng, 11. Tự cải tiến và cổng duyệt, 12.1 Tín hiệu thụ động, 12.2 Holdout ngẫu nhiên (+30 more)

### Community 147 - "test_t9_checkout_spelling.py"
Cohesion: 0.12
Nodes (13): _FakeFs, __init__(), inode(), _fold(), _install(), _Node, _spelling(), test_a_symlink_entry_is_never_chosen() (+5 more)

### Community 148 - "test_outbox_r8_migration_and_limits.py"
Cohesion: 0.22
Nodes (11): _enqueue_hook(), _mk_event(), _record_digest(), _same_bucket_key(), _stream_dir(), test_r8_finding1_legacy_v1_v2_cursor_survives_gap_event_ack_and_backfills_digest(), test_r8_finding2_interrupted_migration_and_frame_reconcile_preserve_binding_count_cap(), _crash_post_bucket() (+3 more)

### Community 150 - "PolicySkillMixin"
Cohesion: 0.11
Nodes (22): Important #4 (I6) — Deterministic Ordering on Restore Pin/Loss No-Op Comparison, apply_reconcile_skill_blocks_in_tx(), PolicySkillMixin, apply_policy_v10(), apply_policy_v9(), carry_forward_skill_policy_from_live(), check_dr_lock_rows(), _decode_activation_grant() (+14 more)

### Community 151 - "InstalledMcpPipeSession"
Cohesion: 0.05
Nodes (14): test_t9_r05_win32_descendant_snapshot_pin_rejects_recycled_child_occupant(), test_t9_r05_win32_spawn_in_job_fail_closed_and_suspended_termination(), test_t9_r05_win32_unpinned_ticks_never_terminates_or_waits_reopened_pid(), inc2_child_env(), _watch_stdin_for_cmd(), _win32_handle_creation_ticks(), _win32_terminate_and_wait_pid(), InstalledServeProcess (+6 more)

### Community 152 - ".claim_and_execute"
Cohesion: 0.11
Nodes (5): _cutoff_from_payload(), _decode_summary_and_sources(), PreparedContinuityCommit, _task_id_from_payload(), pop_worker_observed_output()

### Community 153 - "test_remediation_c04_cas_shard_boundary.py"
Cohesion: 0.19
Nodes (20): blob_path(), _blob_bytes_for_digest(), attempt(), fresh_root(), make_directory_link(), make_readable_by_others(), outside_directory(), put_through_a_linked_new_shard() (+12 more)

### Community 154 - "store_rows"
Cohesion: 0.12
Nodes (15): totals(), attempt_binding(), attempts(), _binding_row(), _EgressPolicy, _field_lineage(), _lineage_tables(), root() (+7 more)

### Community 155 - "Intent"
Cohesion: 0.07
Nodes (31): BootstrapAuthorization, verify_secret_digest(), Intent, held_digests(), classify_reconcile_intent(), validate_policy_intent_payload(), is_uuid(), build_policy_snapshot() (+23 more)

### Community 156 - "test_codex_remediation_c1_c3_i6_i9_m2"
Cohesion: 0.05
Nodes (69): 3. Important #1 (I4/I11 + R1 Upgrade & `NULL` Budget) — `STORE_V13` + `NULL` Budget Replay, 3. P2 (I9) — Frozen `04e51fc` `(12, 9)` Backup Probes & `bd4ef4b` `READY` Swap Tree Verification, 2. P1 (I9) — Both-Store Live Version Fences (`restore.py`) & Matrix / Frozen Binary Alignment, 4. P2 (I9) — Distinct `READY` Swap Oracle & 3-Field `writer.lock` Monotonicity (`test_sp3_skill_restore.py`), 6. C1 Short-Circuit Ordering (`_policy_skills_snapshot.py`), 7.1 Original RED (observed on Round 7 tests BEFORE Round 7 `src/` / `docs/` edits), 7.2 Observed GREEN & Static Checks (after all fixes and restorations), 7. Observed RED -> GREEN & Isolated Code Mutation Check Receipts (+61 more)

### Community 157 - "crash_cases.py"
Cohesion: 0.03
Nodes (131): Endpoint, test_doctor_fix_crash_matrix(), test_doctor_fix_positive_control_and_omission_detection(), _context(), test_attempt_three_dead_letters_after_claim_crash(), test_crash_before_commit_leaves_no_effect_and_one_retry_applies(), test_daemon_crash_preserves_store_and_fences_old_endpoint(), test_incomplete_usage_crash_preserves_unknown_and_identical_retry_is_noop() (+123 more)

### Community 158 - "test_i4_r8_doctor_integrity_settle.py"
Cohesion: 0.11
Nodes (19): _blocked_report(), _run(), _break_blob(), _durable(), _err_code(), _fail_terminal_once(), append_record(), _poke_until() (+11 more)

### Community 159 - "test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals"
Cohesion: 0.13
Nodes (15): find_ssh_keygen(), _armor(), _b64u(), _challenge_from(), _count_immediate_writes(), _Passkey, _passkey_approval(), _s() (+7 more)

### Community 160 - "make_operator_executor"
Cohesion: 0.18
Nodes (9): _await_owner_future(), _check_live_budget(), make_operator_executor(), execute(), _fix_on_owner(), _phase1(), _phase3(), _phase3_doctor() (+1 more)

### Community 161 - "Path"
Cohesion: 0.11
Nodes (7): assert_only_published_init_files(), CrashProbePublisher, FaultyPublisher, _Passthrough, ProcessKilledError, prop_id(), _verify_ca_signed_leaf()

### Community 162 - "._retry_or_dead_letter"
Cohesion: 0.10
Nodes (8): cancel_batch(), read(), retry(), _row_fence(), _commit(), scan(), read(), JobErrorCode

### Community 163 - "BrainError"
Cohesion: 0.02
Nodes (86): parse_capture_batch_ack(), _parse_resume_ref(), _parse_seen_refs(), parse_skill_proposal_ref(), validate_json(), _require_profile_id(), _require_safe_abs_path(), SelectedWorkspace (+78 more)

### Community 165 - "NativeHostReceipt"
Cohesion: 0.07
Nodes (27): 1.1 Phiên bản & bằng chứng quan sát được (read-only), 1.2 Ma trận trường quan sát O2/O9 theo từng loại dữ liệu (`unknown` / `unavailable` fail-closed), 1. Bảng nền host đã xác minh & Ma trận Capture O2/O9 (`Claude Code` & `Codex`), 3.1 Danh mục nhóm lệnh Authority bắt buộc cấu hình `ask` ở Lớp 2 (§11.3 & I3 plan), 3.2 Neo `NativeHostReceipt` & Quy tắc vô hiệu hóa kép, 3. Lớp 2 (§11.3), 11 nhóm lệnh Authority & Vô hiệu hóa `NativeHostReceipt`, 4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4), 4.2 Tách mốc rời `active` và mốc tạo checkpoint `in_progress_unknown` (`SP2-3`/`SP2-4`, §7.3–§7.4) (+19 more)

### Community 166 - "_posix_dev_ino_sim"
Cohesion: 0.05
Nodes (40): _clone_stat_with_dev_ino(), _is_within_exact_components(), _posix_dev_ino_sim(), _alloc_fd(), close(), __init__(), _lex_norm(), _sim_close() (+32 more)

### Community 167 - "WorkspaceBinding"
Cohesion: 0.06
Nodes (24): Kiểm tra lại bản sửa, Kết luận đối chiếu, Quy trình release, Từng finding và cách xử lý, Đối chiếu review ngoài · SP1 đợt 2, Kết quả kiểm tra lại và provenance, Scope và gate, Xử lý từng nhận xét (+16 more)

### Community 168 - "test_tls_expiring_health_zero_request_io_while_periodic_doctor_due"
Cohesion: 0.14
Nodes (22): 2. Sibling Sweep, test_tls_expiring_health_uses_clock_and_no_io(), _bg_frame(), _capture_sql_trace(), _trace(), _in_bg(), _shallow(), _spy_read_tls() (+14 more)

### Community 169 - "test_gate_time_budget.py"
Cohesion: 0.14
Nodes (15): _cli(), _drive(), _Reached, _slow_steps(), test_cli_default_budget_is_300(), test_cli_refuses_invalid_budget_before_any_work(), test_cli_time_budget_is_passed_to_run_gate(), test_run_gate_350s_job_accepted_with_420_budget() (+7 more)

### Community 170 - "_log_rotate.py"
Cohesion: 0.22
Nodes (14): Doctor `--fix` (SP1 đợt 4, I4-4), _finish_shifting(), _is_link_stat(), _map_busy_or_io(), _open_gate(), _parse_state(), _publish_move(), _recover_interrupted_rotations() (+6 more)

### Community 171 - "test_bounded_worker.py"
Cohesion: 0.09
Nodes (31): _assert_alive_then_end(), _bounded(), _bounded_failure(), open_session(), _open(), _pid_of(), _process_gone(), spawn() (+23 more)

### Community 172 - "doctor_probes_sp2.py"
Cohesion: 0.08
Nodes (27): 1. Điểm vào, 2. Năm mặt kiểm, 4. Bằng chứng, Bàn giao I4 → SP2-5 · Năm mặt kiểm M1, host_platform(), build_sp2_capture_probe(), _classify_provenance(), _eval_bootstrap_drift() (+19 more)

### Community 173 - "test_doctor_fix_fail_closed_security_anti_fallback_and_lock_ordering"
Cohesion: 0.14
Nodes (17): _assert_cli_error(), _assert_completed_fix_json(), _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _check_by(), _init_via_installed_wheel(), _running_serve() (+9 more)

### Community 174 - "LoopbackTransportError"
Cohesion: 0.03
Nodes (55): B · T7a stdio độc lập, T7b nối daemon, CaptureClient, LoopbackClient, LoopbackTarget, _prepare_tool_request(), _remaining_budget_s(), _validate_optional_deadline(), _call() (+47 more)

### Community 175 - "serve_config_path"
Cohesion: 0.12
Nodes (12): serve_config_path(), _cli_main(), main(), _mark(), _process_start(), _serve(), _on_ready(), fixture_hooks() (+4 more)

### Community 176 - "_safe_hooks"
Cohesion: 0.09
Nodes (19): _arm_premove_io_error(), _probe_fail_premove(), test_unrelated_process_creation_reads_cannot_cost_the_live_fd_sighting(), advance_close_on_unrelated_stat(), open_file(), read_text(), _closure_fn(), _conn_state() (+11 more)

### Community 177 - "test_doctor_snapshot_groups_and_durability_tier"
Cohesion: 0.09
Nodes (21): _check_by(), _checks_in(), _deny_read_access(), _forbid_network(), _grant_wide_access(), _init_root(), _leave_uncheckpointed_runtime_wal(), _local_durable_fs() (+13 more)

### Community 178 - "Kế hoạch trích xuất Super-brain2"
Cohesion: 0.14
Nodes (13): 1. Nguồn và mục tiêu, 2. Vì sao không copy nguyên được (số đo trên `f83271d`), 3. Kiến trúc đích, 4. Hàng rào tự động (Giai đoạn 0, làm trước khi chuyển code), 5. Phạm vi và thứ tự chuyển, 6. Quy trình chuyển một module, 7. Quyết định cần chủ dự án chốt, 8. Rủi ro (+5 more)

### Community 179 - "test_i4_a1_a2_job_lifecycle.py"
Cohesion: 0.03
Nodes (86): find_active_doctor_job(), _init_doctor_root(), _assert_backward_jump_defers_schedule(), _assert_clean_stop(), _assert_periodic_schedule_settled(), _attach_owner_wait_spy(), _complete_direct_startup(), _count_claimed_reconciles() (+78 more)

### Community 181 - "IdGenerator"
Cohesion: 0.38
Nodes (7): id_timestamp_ms(), IdGenerator, test_clock_rollback_keeps_ids_increasing(), test_counter_overflow_borrows_a_millisecond(), test_id_timestamp_ms_reads_the_embedded_timestamp(), test_ids_are_v7_and_strictly_increasing_across_4096_in_one_ms(), test_ids_from_threads_are_unique()

### Community 182 - "review_web_entry.py"
Cohesion: 0.03
Nodes (30): ReviewSession, open_review_web_server(), _esc(), render_review_html(), _extract_session_cookie(), _HttpReject, ReviewWebServer, _security_headers() (+22 more)

### Community 183 - "test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches"
Cohesion: 0.07
Nodes (18): _clean_env(), FakeRunner, run_with(), test_failed_preflight_is_not_accepted(), test_failed_uv_sync_is_not_accepted_and_worktree_is_removed(), test_failed_worktree_removal_is_reported_and_not_accepted(), test_junit_temp_file_is_removed(), test_phase_failure_is_not_accepted_and_worktree_is_removed() (+10 more)

### Community 184 - "inc3_crash_cases.py"
Cohesion: 0.10
Nodes (40): _context(), test_apply_journal_crash_matrix(), test_case_107_corrupt_backup_halts_rollback_recovery_required(), test_interrupted_rollback_resume_after_crash_through_wheel(), test_matrix_detects_omitted_i33_crashpoint(), test_positive_control_apply_succeeds_without_fault_env(), test_reset_signers_between_crash_and_restart_marks_recovery_required(), _write_json() (+32 more)

### Community 185 - "AuthGate"
Cohesion: 0.09
Nodes (8): Đã hoàn thiện trong kernel SP1 đợt 2, AuthGate, update_credential_capability_bindings(), AuthGrantStamp, ShallowHealthMeta, RequestAuthView, _stamp_for(), _seed_valid_view()

### Community 186 - "Path"
Cohesion: 0.16
Nodes (4): _BasePublisher, _onedrive_reasons(), _rename_noreplace(), DurabilityReport

### Community 187 - "test_imports.py"
Cohesion: 0.16
Nodes (20): Task 1: Scaffold dự án và hàng rào kiến trúc, _edges(), files_over(), find_fault_hooks(), find_package_cycles(), visit(), find_violations(), _imports() (+12 more)

### Community 188 - "fake_link"
Cohesion: 0.15
Nodes (18): default_data_root(), OsPathSafety, _required(), test_default_data_root(), test_default_data_root_missing_variable(), test_inspection_failure_fails_closed(), lstat(), test_linked_ancestor_is_refused() (+10 more)

### Community 190 - ".reconcile_skill_blocks"
Cohesion: 0.07
Nodes (38): Important #8 (I10) — Fence-Safe Markdown Section Extraction on Partial Patches, 1. Observed Original RED (Before Production Edits on Round 5 Bugs), 2. Observed Clean GREEN After Fixes, 3. Important #2 (I10) — Verbatim Legacy Body Bytes & Strict Ambiguity Rejection, 3. Isolated Behavioral Mutation Receipts (5 Mutants Killed & Restored), 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle, 6. Minor #1 (M1) — Trailing Control Characters & Unicode Casefold in JSON Schema, Observed Original RED -> GREEN & Isolated Behavioral Mutation Receipts (`bug-proof-testing`) (+30 more)

### Community 191 - "collect"
Cohesion: 0.11
Nodes (5): collect(), EnvironmentProbe, OsEnvironmentProbe, PathFacts, RootFacts

### Community 192 - "HarnessCaptureContext"
Cohesion: 0.15
Nodes (8): ClaudeCodeCaptureAdapter, CodexCaptureAdapter, HarnessCaptureContext, TranscriptReadResult, _apply_plan_targets(), _make_checkouts(), test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed(), test_claude_and_codex_scoped_transcript_reader_isolates_checkout_session_and_rejects_unsafe_paths()

### Community 193 - "_NonOwnerParentPermissions"
Cohesion: 0.11
Nodes (9): _collect_problems(), inspect_entry(), PermissionProblem, _make_dir_link(), _NonOwnerParentPermissions, stat_physical_identity(), test_r03_win_stat_physical_reads_link_attrs_from_opened_handle(), _toctou_create() (+1 more)

### Community 194 - "read_restore_epoch"
Cohesion: 0.03
Nodes (66): 5.1 Thứ tự phụ thuộc với SP1 Đợt 3 (`I3`), 1. Ma trận Restore đa kho & Epoch (`SP3-2`, ca §20 số 83, 84, 96), SP3 Restore, Version Fence & Crash Matrix (Thiết kế SP3-0), 1.3 Kiểm kê điểm nối (seam) trên SP2-5 (`6cba78a`) và hai mở rộng cần cho SP3, Xử lý review kế hoạch SP1 đợt 3 và SP2 · 18/11/2026, Đối chiếu 11 lens, Bảng đối chiếu 11 Lens (gồm cả bề mặt mới thêm của bản sửa), Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện (+58 more)

### Community 195 - "LockHandle"
Cohesion: 0.09
Nodes (8): LockFactory, LockHandle, LockProbePort, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _PortOnlyLockFactory, _PortOnlyLockHandle

### Community 196 - "test_i2_close_01_canonical_compat.py"
Cohesion: 0.16
Nodes (13): _assert_manifest_raw_u007f(), _Choice, _DictSub, _FloatSub, _ListSub, _pre_r41_json(), _rewrite_manifest_pre_r41(), _sha256_tag() (+5 more)

### Community 197 - "test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths"
Cohesion: 0.09
Nodes (9): _daemon(), _bg(), _on_ready(), _make_dir_link(), _post_tls(), test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths(), __init__(), object_problems() (+1 more)

### Community 198 - "PolicySessionMixin"
Cohesion: 0.14
Nodes (3): SessionBindingRecord, _decode_binding(), PolicySessionMixin

### Community 200 - "test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator"
Cohesion: 0.12
Nodes (6): test_r22_03_select_staging_dir_zero_side_effects_on_wrong_volume(), _spy_mkdir(), test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator(), _spy_fstat(), _spy_win_id(), _trigger_swap()

### Community 201 - "_skill_delivery_store.py"
Cohesion: 0.19
Nodes (9): has_unresolved_pin_loss_sql(), list_pins_for_repo_sql(), read_skill_delivery_item_sql(), read_skill_get_result_sql(), record_skill_delivery_tx(), record_skill_get_result_tx(), SkillDeliveryHeaderRow, SkillDeliveryMixin (+1 more)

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
Cohesion: 0.05
Nodes (41): describe_exception(), CaptureDoctorProbePort, DoctorAccountingLock, DoctorBootstrapDrift, DoctorDaemonStats, DoctorIdentityStats, DoctorJevStats, DoctorJournalInfo (+33 more)

### Community 207 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.10
Nodes (22): _both_paths(), _expand_class(), _filtered(), _fixed_token_failures(), fixed_token_samples(), _key_value_cases(), key_value_names(), test_r2_added_fixed_token_shape_is_redacted() (+14 more)

### Community 208 - ".reconcile_skill_blocks"
Cohesion: 0.21
Nodes (10): 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit, 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof, 4. P2 (C1) — Bounded Integer Parsing for `main.meta.schema_version` (`> 18` Digits / `ValueError`), extract_live_store_snapshot_from_conn(), _has_symlink_or_reparse_chain(), hold_live_store_snapshot_lock(), read_live_store_snapshot_details(), resolve_canonical_live_store_db() (+2 more)

### Community 209 - "test_kinds.py"
Cohesion: 0.15
Nodes (21): Review vòng 3, validate_envelope(), _validated_payload(), invalid(), test_actor_outside_pattern_is_rejected(), test_core_kinds_match_the_brief(), test_entry_kind_definition_must_be_consistent(), test_every_field_type_accepts_its_values() (+13 more)

### Community 210 - "test_cli_review_continue_and_operator_proposal_continue"
Cohesion: 0.20
Nodes (13): _create_md_proposal(), Ctx, _now_utc_fn(), _open_ctx(), _run_reconcile(), _seed_partial_apply(), _fail_second(), _ssh_enrollment() (+5 more)

### Community 211 - "test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks"
Cohesion: 0.08
Nodes (5): test_raising_future_callbacks_log_static_code_without_leaking_exception_text_or_traceback(), test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks(), _hold_owner_c(), _on_ready_c(), _run_serve_c()

### Community 212 - "2. Sibling Sweep"
Cohesion: 0.29
Nodes (7): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 1 (P1) — Replay ACK `writer_status` vs. Live Fence Equality, Finding 3 (P2) — Strict DDL Contract Verification in Store v8 Migration (`_handoff_schema.py`), SP2-4 Review Fix Note (`cbd9bf7` → Remediation Round 1)

### Community 213 - "assert_not_stored_policy_not_holder_ack_pair"
Cohesion: 0.24
Nodes (7): evaluate_takeover_edit_gate(), HandoffTakeoverEditDecision, test_takeover_edit_gate_scopes_not_stored_policy_to_open_handoff_takeover(), gate(), test_f2_not_stored_policy_with_not_holder_ack_pair_decides_by_context(), assert_not_stored_policy_not_holder_ack_pair(), gate()

### Community 214 - "test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification"
Cohesion: 0.14
Nodes (4): test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification(), _is_endpoint_target(), publish(), write_new()

### Community 215 - "Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native"
Cohesion: 0.29
Nodes (7): 2. Cơ chế pin source, khác biệt spec và provenance artifact, 3. Baseline Task 8 và ma trận Gate / OS của Task 9, 4. Verdict Q4 · Kết nối native theo từng host, 5. Đối chiếu §20, bảng crash và giới hạn phải giữ khi đóng, Baseline lịch sử tại pin Task 8 (`3527a99803059cb06b5120cd18edea2e1a828857`), Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native, Ma trận Gate & OS cho commit cuối Task 9 (`codex/sp1-i2-task9`)

### Community 216 - "_Glob"
Cohesion: 0.15
Nodes (3): _Glob, _glob_units(), _unit_regex()

### Community 217 - "_hook_adapter_bridge.py"
Cohesion: 0.18
Nodes (11): AdapterCaptureStatus, adapt_native_hook_payload(), _compute_dedup_key(), _extract_native_payload(), _extract_raw_session_id(), prepare_native_hook(), _build(), PreparedNativeHook (+3 more)

### Community 218 - "classify_below_root_failure"
Cohesion: 0.10
Nodes (10): _is_reparse_or_link(), _iter_non_link_paths(), _non_symlink_tree(), _scandir_walk_entries(), _tree(), classify_below_root_failure(), is_not_found_cause(), is_not_found_error() (+2 more)

### Community 219 - "AuthSnapshot"
Cohesion: 0.04
Nodes (11): SystemClock, SystemMonotonicClock, AtomicRequestAuthState, _CallableMonotonicClock, _MutableRequestAuthState, apply_credential_capability_bindings(), AuthSnapshot, collect_credential_capability_bindings() (+3 more)

### Community 220 - "harness/__init__.py"
Cohesion: 0.15
Nodes (8): _parse_version_line(), probe_installed_host_version(), probe_observed_host_versions(), __getattr__(), find_host_executable(), _is_link_or_non_regular(), probe_windows_codex_appx_version(), run_host_version_command()

### Community 221 - "ast"
Cohesion: 0.20
Nodes (9): _ctx_names(), _name(), test_w02_checker_accepts_the_owner_shape(), test_w02_checker_refuses_breaches(), test_w02_only_the_owner_path_sets_canonical_payload_from_verified_bytes(), _tree(), violations(), test_codex_bootstrap_proposes_checkout_scoped_authority_prompt_rules() (+1 more)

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

### Community 229 - "_skill_schema.py"
Cohesion: 0.19
Nodes (8): 4. Important #2 (I7) — Immutable Outcome Checkout Provenance, resolve_legacy_outcome_checkout_in_db(), _table_exists(), apply_skill_store_v12(), apply_skill_store_v13(), _backfill_skill_submission_outcome_checkouts(), has_skill_store_v12_tables(), _upgrade_lineage_source_projection()

### Community 230 - "IdempotencyRow"
Cohesion: 0.21
Nodes (7): IdempotencyRow, decode_idempotency_row(), delete_idempotency_rows(), read_idempotency_row(), select_expired_rows(), validate_c4_clock(), write_idempotency_row()

### Community 231 - "test_t8_closure_wire.py"
Cohesion: 0.22
Nodes (15): _accepted(), _at_size(), _body_len(), _command(), _nested(), _refused(), test_c03_array_length_boundary(), test_c03_body_exactly_at_size_cap_is_accepted() (+7 more)

### Community 232 - "_drive"
Cohesion: 0.20
Nodes (6): _belongs(), _Clock, _drive(), _Scenario, test_c07_overlapping_requests_never_emit_an_ok_sample_with_another_requests_spans(), test_c07_positive_control_sequential_requests_give_ok_samples_with_own_spans()

### Community 233 - "test_win32_failed_child_setup_releases_owned_resources"
Cohesion: 0.16
Nodes (7): StartedShard, popen(), test_win32_failed_child_setup_releases_owned_resources(), capture_child(), remember_job(), test_win32_second_pump_start_failure_rolls_back_child(), capture_child()

### Community 234 - "Trace"
Cohesion: 0.15
Nodes (8): error_code(), main(), pin(), Trace, exchange(), hooks(), reserved(), response()

### Community 235 - "TransportTemplate"
Cohesion: 0.06
Nodes (28): _is_valid_abs_path(), _is_valid_wait_ms(), main(), _parse_bootstrap_args(), _parse_cli_args(), _parse_doctor_args(), _parse_restore_args(), _parse_review_args() (+20 more)

### Community 238 - "locks.py"
Cohesion: 0.21
Nodes (6): _is_disk_full(), map_os_error(), OsLockFactory, _OsLockHandle, _Overlapped, _probe_held_os()

### Community 239 - "_ScandirStatEntryProxy"
Cohesion: 0.09
Nodes (6): _on_stat(), _wrapped(), _ScandirIterProxy, _ScandirStatEntryProxy, _SecureDirHookPermissions, _symlink_mode_stat()

### Community 240 - "gate-windows-worker"
Cohesion: 0.17
Nodes (15): strategy, strategy, strategy, strategy, if, name, runs-on, strategy (+7 more)

### Community 241 - "_FakeTlsLoopbackServer"
Cohesion: 0.17
Nodes (6): _FakeTlsLoopbackServer, _read_http_request(), _drop_after_identity_handler(), _wrong_tuple_handler(), _handler(), _write_http_json()

### Community 242 - "test_t8_closure_privacy_r5_shapes.py"
Cohesion: 0.38
Nodes (10): _filtered(), _kv_with(), _patch(), test_r5_added_fixed_shape_is_applied_to_every_match(), test_r5_added_key_value_alternative_shape_is_applied(), test_r5_positive_control_unpatched_text_without_a_match_is_kept(), test_r5_wider_shipped_auth_header_rule_redacts_new_matches(), test_r5_wider_shipped_auth_scheme_rule_redacts_new_matches() (+2 more)

### Community 243 - "verify_launch_checkout"
Cohesion: 0.20
Nodes (9): Task 7 · CLI và MCP stdio shim, _is_within_checkout(), verify_launch_checkout(), select_workspace(), WorkspaceProfile, _make_secure_dir(), _sample_profile(), test_multi_root_host_requires_selected_profile() (+1 more)

### Community 244 - "verify_live_layer2_harness"
Cohesion: 0.17
Nodes (8): _candidate_checkouts(), probe_sp2_layer2_readonly(), _table_exists(), has_harness_config_presence(), _matching_checkouts(), _norm_path(), _safe_opaque_version(), verify_live_layer2_harness()

### Community 245 - "Connection"
Cohesion: 0.06
Nodes (27): 2. Sibling Sweep, apply_capture_store_v6(), apply_continuity_store_v7(), _create_continuity_tables(), _create_link_table(), _create_sweep_table(), _definitions(), _drop_legacy_copies() (+19 more)

### Community 246 - "2. Sibling sweep"
Cohesion: 0.18
Nodes (10): 1. Invariant, 2. Sibling sweep, 3. Lens table, Bảng Tiêu Chí A1–A7 Cho Các File Đã Sửa Trên `remediate-runtime-opt`, Finding Reseal2-P2b (P2): Tách Hai Nhánh Envelope Uncertain Theo Đặc Tả §6.5 (`crash_cases.py`, `sp1-crash-table.md`), drop_episode(), _assert_in_commit_cutoff_unknown(), _assert_transport_uncertain() (+2 more)

### Community 247 - "durable.py"
Cohesion: 0.15
Nodes (20): Task 5: `durable_publish` và mức độ bền, _components(), DarwinPublisher, _detect_darwin(), detect_fs(), _detect_linux(), _detect_windows(), _existing_ancestor() (+12 more)

### Community 248 - "physical_checkout"
Cohesion: 0.10
Nodes (19): build_registration(), canonical_remote_locator(), _file_locator(), _host_port(), _invalid(), _is_absolute(), _locator(), physical_checkout() (+11 more)

### Community 249 - "Txn"
Cohesion: 0.08
Nodes (13): Task 9: CAS có holder, D1. Khởi động theo nhu cầu từ phiên owner, D2. Định danh daemon trước khi gửi bí mật, D3. Principal, quyền và bootstrap giữa hai đợt, D4. Side effect và replay, D5. Deadline, hàng đợi và recovery, D7. Phạm vi công bố tool và nghiệm thu, D8. Gate native và điều kiện trước khi code (+5 more)

### Community 250 - "test_n03_long_wrapper_run_token_is_decided_in_linear_time"
Cohesion: 0.40
Nodes (3): _shape_ok(), check(), test_n03_long_wrapper_run_token_is_decided_in_linear_time()

### Community 251 - ".__init__"
Cohesion: 0.83
Nodes (3): _expire(), _gc(), _note()

### Community 252 - "RealPytestRunner"
Cohesion: 0.26
Nodes (5): RealPytestRunner, reasons_naming(), run_gate_on(), test_a_run_with_a_non_strict_xpass_is_not_accepted(), test_passes_and_expected_failures_are_still_classified_as_such()

### Community 253 - "test_codex_remediation_c3_i5_i11"
Cohesion: 0.10
Nodes (23): Critical Findings, I10 — Fragile Regex `extract_sections` Truncating Procedure on Repeated Headers or Fences, I11 — `prepare_task` Delivery Exceeding `context_budget_tokens` via Over-Budget Continuity L0, I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`, I5 — Selection vs Delivery & Commit Eligibility Divergence, I7 — Missing `checkout_id` Authorization on Skill Episode & Outcome Replay/Conflict Masking, Important Findings, M1 — JSON Schema vs Runtime `SkillPatchInput` Divergence (+15 more)

### Community 254 - "pytest"
Cohesion: 0.02
Nodes (80): 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle, main(), run_fixture_rehearsal(), _write_bootstrap(), compute_harness_config_digest(), _Filetime, TargetBasePrecondition, _b64u() (+72 more)

### Community 257 - "Counter"
Cohesion: 0.23
Nodes (7): append(), committed_state(), Counter, open_v1_and_append(), registry(), test_handler_downgrade_with_live_tables_is_refused_before_any_write(), test_the_matching_version_still_opens_writes_and_rebuilds()

### Community 258 - "test_t8_closure_privacy_r4_literals.py"
Cohesion: 0.35
Nodes (7): _filtered(), optional_literal_shape(), test_r4_added_key_value_alternative_ending_in_escape_then_literal_is_redacted(), test_r4_added_shape_with_optional_literal_redacts_both_spellings(), test_r4_escape_alternative_near_misses_are_kept(), test_r4_optional_literal_shape_near_misses_are_kept(), _with_alternative()

### Community 260 - "plan_claude_bootstrap"
Cohesion: 0.16
Nodes (14): _adopt_legacy(), BootstrapPlan, BootstrapTargetPlan, _capture_handler(), _checkout_capture_paths(), _expected_digest(), _guidance_body(), _managed_hook_groups() (+6 more)

### Community 261 - "test_outbox_r9_ack_cursor_bounds.py"
Cohesion: 0.27
Nodes (7): _ack(), _enqueue_hook(), _mk_event(), _stream_dir(), test_r9_p1_sparse_ack_boundary_v3_upgrade_retry_and_new_enqueue(), test_r9_p1_v3_boundary_upgrade_via_pending_binding_and_gap_and_ack_page_cap(), _write_cursor_json()

### Community 262 - "WindowsPublisher"
Cohesion: 0.23
Nodes (5): _move_file_ex(), WindowsPublisher, _winerror(), test_windows_flags_use_write_through(), spy()

### Community 263 - "Super-brain2 Parallel Development Implementation Plan"
Cohesion: 0.17
Nodes (12): A · Tiếp tục và đóng Task 6b, C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim, Global Constraints, Ngân sách full gate, Phân công có thể bắt đầu song song, Phần có thể làm song song sau SP1 đợt 2, Quy tắc tích hợp, Quyết định ngày 01/12/2026 cho các mốc nội bộ trên Windows (+4 more)

### Community 264 - "make_bootstrap_auth"
Cohesion: 0.03
Nodes (88): create_store_tls(), CaptureProducerBinding, is_trusted_bootstrap_issuer(), compute_session_ref(), test_capture_events_route_capability_separation_and_digest_gate_on_live_server(), _publish_cap_auth(), send(), trusted_tmp() (+80 more)

### Community 265 - "steps"
Cohesion: 0.26
Nodes (12): EVENT_BASE, EVENT_NAME, steps, steps, env, id, if, name (+4 more)

### Community 267 - ".path"
Cohesion: 0.13
Nodes (14): test_main_with_explicit_argv_never_replaces_the_calling_process(), _make_dir_link(), _act(), _act2(), _flip_action(), _do(), _do(), _do() (+6 more)

### Community 268 - "_wire_catalog.py"
Cohesion: 0.11
Nodes (21): ToolCatalog, ToolSpec, build_catalog(), _build_defs_closure(), _clone_catalog(), _collect_local_def_refs(), _read_schema_bytes(), normalize_shim_args() (+13 more)

### Community 269 - "test_a_retry_in_a_new_process_syncs_cas_before_the_ref"
Cohesion: 0.28
Nodes (7): FailingParentSync, held(), store(), test_a_retry_in_a_new_process_syncs_cas_before_the_ref(), observed(), test_a_retry_whose_cas_resync_fails_again_fails_and_records_no_ref(), test_the_put_after_a_failed_resync_syncs_cas_again()

### Community 270 - "sp2_crash_child.py"
Cohesion: 0.19
Nodes (12): main(), _mark(), _process_start(), _run_capture_serve(), _on_ready(), _run_continuity_worker(), _run_handoff_serve(), _on_ready() (+4 more)

### Community 271 - "gate-macos-aggregate"
Cohesion: 0.18
Nodes (10): env, T9_TEST_SEAL_R19_SHA256, if, name, needs, runs-on, timeout-minutes, jobs (+2 more)

### Community 273 - "toml_tables.py"
Cohesion: 0.18
Nodes (11): _extract_trailing_trivia(), _insert_trivia(), _locate_leaf_slot(), merge_toml_table(), _parse_toml(), _plain_dict(), remove_toml_table(), _validate_path() (+3 more)

### Community 274 - "architecture/test_remediation_i2_os01.py"
Cohesion: 0.33
Nodes (9): find_os_boundary_violations(), _is_forbidden_module(), _is_os_adapter_path(), OsBoundaryViolation, _scan_file(), test_no_os_branching_outside_os_adapters(), test_scanner_allows_os_adapters_and_non_platform_stdlib_uses(), test_scanner_catches_forbidden_os_modules_at_any_depth() (+1 more)

### Community 276 - "Phát hiện"
Cohesion: 0.20
Nodes (10): Báo cáo review độc lập SP3-0, F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7, F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống, F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất, F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Phát hiện (+2 more)

### Community 277 - "Phát hiện cần xử lý"
Cohesion: 0.20
Nodes (10): Báo cáo re-review độc lập SP3-0 · Vòng 2, Kết quả đối chiếu F1–F6, Phát hiện cần xử lý, Phạm vi, R2-01 · P1 · Restore cả hai kho thiếu quy tắc thu hồi skill không hết hạn, R2-02 · P2 · Quy tắc từ chối epoch cũ loại cả revision còn trong snapshot, R2-03 · P2 · Fixture O5 buộc đề cử lesson chưa active, R2-04 · P1 · Đường khôi phục activation bỏ ngỏ kiểm quyền hiện hành (+2 more)

### Community 278 - "ToolCommand"
Cohesion: 0.03
Nodes (27): ToolCommand, encode_call(), test_loopback_client_connect_sets_tcp_nodelay_before_connect(), test_socket_configuration_failure_releases_slot_before_tls_and_next_connection_succeeds(), _episode_args(), _admitted_succeeded(), _job_succeeded(), _pred() (+19 more)

### Community 279 - "worker"
Cohesion: 0.33
Nodes (9): worker(), close(), commit(), connect(), execute(), rollback(), span(), wrap() (+1 more)

### Community 280 - "_checkout_config.py"
Cohesion: 0.24
Nodes (5): _codex_rule_file_digests(), compute_checkout_config_digest(), _json_loads_mapping(), strip_forbidden_client_keys(), codex_layer2_rules_text()

### Community 281 - "test_any_exception_from_the_real_probe_is_a_reason"
Cohesion: 0.29
Nodes (5): assert_refused_naming(), run_gate_green(), test_any_exception_from_collect_environment_is_a_reason(), broken(), test_any_exception_from_the_real_probe_is_a_reason()

### Community 282 - "Ready"
Cohesion: 0.23
Nodes (8): Ready, _serve_daemon(), _bg(), _on_ready(), _daemon(), _bg(), _on_ready(), _post_tls()

### Community 283 - "test_preadmission_scratch_resists_squatted_tmp_and_rejects_symlink_scratch_base"
Cohesion: 0.29
Nodes (10): _loosen_file(), test_preadmission_scratch_resists_squatted_tmp_and_rejects_symlink_scratch_base(), _plant_once(), racing_mkdir(), racing_os_mkdir(), racing_rename(), racing_rename_dir(), racing_replace() (+2 more)

### Community 284 - "._rebind_live"
Cohesion: 0.15
Nodes (6): outcome_to_json(), build_review_apply_service(), DaemonRestoreHandler, LazyConfigMerger, ensure_maintenance_backend(), RestoreOutcome

### Community 285 - "Plan triển khai SP3 · Vòng skill"
Cohesion: 0.18
Nodes (11): Bản đồ module, Phạm vi, lựa chọn và đường găng, Plan triển khai SP3 · Vòng skill, Ràng buộc chung, SP3-0 · O11 và khóa quyết định thiết kế, SP3-2 · Lưu revision, head, pin và restore, SP3-3 · `submit_episode`, privacy và `skill_activate`, SP3-4 · Selector offline và hai cách đọc `get_artifact` (+3 more)

### Community 286 - "portability"
Cohesion: 0.22
Nodes (8): jobs, portability, name, permissions, contents, if, needs, runs-on

### Community 287 - "test_t8_closure_privacy_r3_casefold.py"
Cohesion: 0.29
Nodes (5): added_shape(), _filtered(), test_r3_added_case_insensitive_fixed_shape_is_redacted_on_both_branches(), test_r3_added_case_insensitive_shape_near_misses_are_kept(), test_r3_existing_case_insensitive_key_value_rule_matches_folded_spelling()

### Community 289 - "5. Danh tính, bản ghi và lưu trữ"
Cohesion: 0.20
Nodes (10): 5.1 Principal và quyền, 5.2 Repo, checkout và snapshot, 5.3 Các loại bản ghi, 5.4 Commit, ACK, độ bền và replay, 5.5 Một chủ ghi, 5.6 Thời hạn lưu, tham chiếu CAS, tombstone và quarantine, 5.7 Backup, restore và policy store, 5.8 Phiên bản và migration (+2 more)

### Community 291 - "test_posix_append_never_drops_a_record_when_its_lock_stays_contended"
Cohesion: 0.20
Nodes (3): test_posix_append_never_drops_a_record_when_its_lock_stays_contended(), test_posix_publish_no_replace_hardlink_fallback_preserves_late_target(), test_windows_publish_no_replace_uses_write_through_without_replace_existing()

### Community 292 - "Phát hiện"
Cohesion: 0.25
Nodes (8): Báo cáo re-review độc lập SP3-0 vòng 3, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 2, R3-01 · P1 · Restore khi mất policy sống chưa bảo toàn thu hồi skill, R3-02 · P1 · Restore kho chính có thể tái áp activation từ grant của đời kho cũ, R3-03 · P2 · Ca full ref đang ghim đúng bản head nên bỏ lọt lỗi, R3-04 · P2 · Contract ReadAck skill chưa chốt digest bắt buộc

### Community 293 - "test_windows_m1_workflow_fallback_selector_behavior"
Cohesion: 0.22
Nodes (4): test_ci_seal_helper_rejects_changed_input_and_changed_manifest(), test_windows_m1_workflow_fallback_selector_behavior(), _git(), _run_case()

### Community 294 - "GIT_CONFIG_COUNT"
Cohesion: 0.54
Nodes (8): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, env, env, env, env, env

### Community 297 - "test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access"
Cohesion: 0.24
Nodes (3): _read_from_wheel(), test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access(), __enter__()

### Community 298 - "Bàn giao SP1 đợt 1: nền tảng storage"
Cohesion: 0.16
Nodes (11): Bàn giao SP1 đợt 1: nền tảng storage, Bảng crash và các tình huống storage, Bằng chứng và tiếp tục, C01–C08 sau remediation, Các giới hạn phải giữ khi đóng, Môi trường và receipt, Phạm vi, Lượt 1 (+3 more)

### Community 299 - "KernelPrivacyScanner"
Cohesion: 0.15
Nodes (5): KernelPrivacyScanner, _mask_fs_paths(), _reject_nonfinite(), PrivacyCanaryProbeResult, _RecordingPrivacyScanner

### Community 300 - "test_t9_privacy_non_retention.py"
Cohesion: 0.39
Nodes (5): _apply(), _retained_probe_strings(), test_entropy_redaction_preserves_ascii_whitespace_control_and_non_ascii_boundaries(), test_repeated_apply_does_not_retain_input_tokens_in_compiled_policy_or_module_caches(), test_userinfo_redaction_preserves_whitespace_non_ascii_control_and_multi_url_boundaries()

### Community 301 - "Báo cáo re-review độc lập SP3-0 vòng 4"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 4, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 3, R4-01 · P1 · Mở khóa sau disaster recovery chưa có tiêu chí xác nhận lịch sử chặn, R4-03 · P2 · Mã degraded sau disaster recovery còn thiếu trong hợp đồng wire

### Community 302 - "platform_traits"
Cohesion: 0.32
Nodes (5): _default_windows_scratch_base(), _find_in_abs_dirs(), platform_traits(), system_temp_dir(), _system_temp_dir()

### Community 304 - "windows"
Cohesion: 0.29
Nodes (7): run, windows, shell, defaults, if, runs-on, timeout-minutes

### Community 305 - "1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6)"
Cohesion: 0.25
Nodes (8): 1.1 Bản đặc tả đã tham chiếu, 1.2 Ghim các nhánh & SHA tham chiếu, 1.4 Đầu mối phối hợp file dùng chung (sau khi ghim baseline SP2), 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6), 2.1 Định nghĩa vận hành trước khi đo, 2.2 Ba thí nghiệm O11 (trạng thái thực thi: `not_run`), 2. Giao thức thực nghiệm O11 và trạng thái hiện tại (SP3-0 mục 1–4), SP3-0 · Hồ sơ O11, Đề xuất Thiết kế §19 và Ghim Baseline SP2

### Community 306 - "OsAdapters"
Cohesion: 0.02
Nodes (115): read_daemon_config(), verify_server_tls_files(), _complete_init_under_runtime(), drop_stages(), persist(), sweep_prefix(), track_stage(), _enroll_or_verify_signer() (+107 more)

### Community 308 - "StoreKernelTx"
Cohesion: 0.09
Nodes (10): MirrorCandidate, SourceSnapshot, _decoded(), _lineage_ref(), _mirror_candidate(), _snapshot(), StoreKernelTx, build() (+2 more)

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
Cohesion: 0.04
Nodes (43): Task 2: `core` — lỗi, canonical digest, UUIDv7, crashpoint, _invalid(), _Reader, _sk_flags(), SshSigVerifier, _unauthenticated(), _invalid(), _unauthenticated() (+35 more)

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

### Community 322 - "continuity_refresh_handler"
Cohesion: 0.18
Nodes (4): continuity_refresh_handler(), ContinuityExecutorPort, _RuntimeLike, WorkerJobContext

### Community 323 - "test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage"
Cohesion: 0.25
Nodes (4): test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage(), frame(), read_first(), GatedObserver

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

### Community 330 - "test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race"
Cohesion: 0.08
Nodes (23): _lazy_ssh_verifier(), _verified_ssh_scratch_dir(), _ensure_scratch_base(), _adapters_with_scratch_base(), _adapters_with_secure_hook(), _grant_inheritable_admin_ace(), _make_wide_dir(), test_r7_ensure_scratch_base_concurrent_barrier_race() (+15 more)

### Community 331 - "test_writable_shim_observes_commit_unknown_before_release"
Cohesion: 0.11
Nodes (12): Câu hỏi cần chủ dự án quyết định, Ghi chú quy trình, Kết luận, Phát hiện, Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs), intercept_sends(), wrap(), send() (+4 more)

### Community 332 - "Báo cáo re-review độc lập SP3-0 vòng 7"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 7, Giới hạn, Phát hiện, Phạm vi và xác minh, R7-01 · P2 · Fixture gán đổi epoch cho thao tác restore riêng policy, R7-02 · P2 · Oracle không đọc CAS mâu thuẫn với việc dựng handoff L0

### Community 333 - "test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe"
Cohesion: 0.15
Nodes (7): test_concurrent_future_cancel_and_unexpected_owner_exit_keep_loop_safe(), _arm_cancel_on_delivery(), _pause_once_for_cancel(), _wrapped_done(), _wrapped_set_exception(), _wrapped_set_result(), _hold_owner_gate()

### Community 334 - "ShardRunner"
Cohesion: 0.09
Nodes (32): Call, _extract_usefixtures_names(), FakeClock, _junit_for_shard(), _pytest_calls(), _pytest_phase(), _run_shards(), _selected_pytest_files() (+24 more)

### Community 335 - "SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan"
Cohesion: 0.29
Nodes (7): Phạm vi và handoff, Review Focus, SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan, T0 · Spike native trước khi chốt transport và schema, Task 5 · Durable jobs và recovery, Task 9 · Native connection và bàn giao đợt 2, Ánh xạ §20 và điều kiện đóng

### Community 338 - "verify_profile_tls_identity"
Cohesion: 0.29
Nodes (7): ExpectedDaemonIdentity, _fallback_from_policy(), _load_server_cert(), _mismatch(), resolve_expected_identity(), _same_endpoint(), verify_profile_tls_identity()

### Community 339 - "Báo cáo re-review độc lập SP3-0 vòng 6"
Cohesion: 0.40
Nodes (5): Báo cáo re-review độc lập SP3-0 vòng 6, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 5, R6-01 · P2 · Fixture replay DR chưa khớp request và response MCP

### Community 340 - "Kết quả O11a qua OpenRouter"
Cohesion: 0.29
Nodes (6): Kết quả chấm cuối O11a/b, Kết quả O11a qua OpenRouter, Kết quả O11a sau nhắc và thay môi trường O11b, Lượt làm rõ M3 và chẩn đoán Codex, O11a/b · Receipt review ngày 05/12/2026, Đính chính cấu hình Claude Code

### Community 342 - "test_lock.py"
Cohesion: 0.36
Nodes (7): observed(), checked(), digest(), main(), selected_paths(), snapshot(), visit()

### Community 343 - "_kernel_base.py"
Cohesion: 0.03
Nodes (60): 2.1 Danh tính phiên gắn kép hai kho (`session_ref`), 2.2 Hồ sơ người nhận theo đoạn phiên (`SessionSegment`), 2.3 Phân loại `ExposureEvidence` trên từng `Event` / item (§7.2, §8.10), 2. Hồ sơ người nhận theo `SessionSegment` & Bằng chứng tiếp xúc `ExposureEvidence` (§7.2, §8.10), 1. Invariant, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `events_since_agent` Must Track Cumulative Committed Events Since the Last Agent Write, SP2-4 Review Fix Note (`b7c35b9` -> Remediation Round 6) (+52 more)

### Community 345 - "spawn_serve_child"
Cohesion: 0.38
Nodes (3): inc2_child_command(), spawn_migrate_child(), spawn_serve_child()

### Community 348 - "6. Contract `mcp-tools-v2` (Q17)"
Cohesion: 0.33
Nodes (6): 6.1 Tám tool, 6.2 Quy tắc chung, 6.3 Idempotency, 6.4 Job, 6.5 Deadline, 6. Contract `mcp-tools-v2` (Q17)

### Community 350 - "WorkspaceBinding"
Cohesion: 0.13
Nodes (8): Finding mới, Ghi chú, Kết luận, Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài, observe_within_budget(), WorkspaceBinding, SnapshotObservation, SnapshotObserver

### Community 366 - "workspace_transition_matches"
Cohesion: 0.47
Nodes (3): _is_concrete_scope(), _is_valid_digest(), workspace_transition_matches()

### Community 367 - "init_store_cloned"
Cohesion: 0.40
Nodes (3): init_store_cloned(), _rebase(), test_init_store_cloned_isolates_distinct_signers_and_rewrites_db_metadata()

### Community 370 - "_explicit_owner_adapters"
Cohesion: 0.32
Nodes (11): _explicit_owner_adapters(), _is_abs_path(), main(), _OfflineRestoreArgs, _parse_owner_args(), _parse_restore_owner_args(), _run_migrate(), _run_restore() (+3 more)

### Community 371 - "FakeClock"
Cohesion: 0.22
Nodes (3): FakeClock, test_loopback_server_handshake_timeout_keeps_earlier_stop_cutoff(), test_loopback_server_handshake_timeout_uses_one_second_absolute_cap()

### Community 372 - "_decode"
Cohesion: 0.70
Nodes (5): _decode(), _int(), _json(), _malformed(), _text()

### Community 380 - "SP3-0 · Fix note sau review toàn bộ SP3"
Cohesion: 0.40
Nodes (4): F6 · Receipt khi đọc skill, Rà mã sản phẩm SP3-1, Rà độc lập gói A, SP3-0 · Fix note sau review toàn bộ SP3

### Community 381 - "LedgerEntry"
Cohesion: 0.05
Nodes (29): Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution, PolicyView, _StaticRoPolicyView, apply_to_handlers(), iter_entries(), LedgerEntry, read_entries(), _corrupt() (+21 more)

### Community 383 - "5. Phân loại lỗi, redaction và quy tắc stop/cleanup"
Cohesion: 0.50
Nodes (4): 5. Phân loại lỗi, redaction và quy tắc stop/cleanup, Kiểm soát rò rỉ dữ liệu trong evidence, Mã trạng thái và stage lỗi chuẩn, Quy trình dừng và cleanup sau mỗi lần thử

### Community 385 - "SP3-0 Pre-Review Note (11-Lens Check)"
Cohesion: 0.50
Nodes (3): 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1, 3. Yêu cầu dành cho Reviewer độc lập, SP3-0 Pre-Review Note (11-Lens Check)

### Community 387 - "_inject_close_fail_2"
Cohesion: 0.50
Nodes (3): _inject_close_fail_1(), _boom(), _inject_close_fail_2()

### Community 392 - "main"
Cohesion: 0.40
Nodes (3): main(), _parse_shim_profile_arg(), _write_stderr()

### Community 394 - "Fix Note · Re-review SP3-0 Vòng 3 (R3-01..R3-04)"
Cohesion: 0.67
Nodes (3): Fix Note · Re-review SP3-0 Vòng 3 (R3-01..R3-04), R3-02 · P1 · Ghim `recovery_grant` của `skill_activate` với `expected_restore_epoch`, R3-03 · P2 · Ca đối nghịch ghim bản lịch sử (`epoch=1`) khi head đã tiến (`epoch=2`)

### Community 395 - "Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03)"
Cohesion: 0.67
Nodes (3): Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03), R4-01 · P1 · Cổng đối soát DR duy nhất `reconcile_skill_blocks` kiểm kê 100% ref snapshot, R4-03 · P2 · Bổ sung `"skill_revocation_history_unknown"` vào hợp đồng wire & fixture SP3-1

### Community 404 - "Báo cáo re-review độc lập SP3-0 vòng 8"
Cohesion: 0.50
Nodes (4): Báo cáo re-review độc lập SP3-0 vòng 8, Kiểm tra đã chạy, Kết quả, Phạm vi

### Community 408 - "inc2_native_owner.py"
Cohesion: 0.04
Nodes (62): _utc_now_z(), test_lsof_output_with_one_holder_on_two_fds_names_it(), test_lsof_output_with_two_holders_is_ambiguous(), test_proc_net_tcp_ip_matching_and_stripped_env_hygiene(), _bad_lookup(), _before(), _child_bootstrap(), _find_pid_by_socket_inode() (+54 more)

### Community 414 - "KernelIdempotencyStore"
Cohesion: 0.05
Nodes (13): Behavioral Mutation Receipts (Bug-Proof Testing), Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification, Critical Findings, SP3-6 Codex Round 2 Remediation — 3-Part Fix Notes & Mutation Receipts, Task 12: Retention và tombstone, StagedBlob, KernelIdempotencyStore, _after() (+5 more)

### Community 422 - "ports/skills.py"
Cohesion: 0.04
Nodes (38): 3.9 Kiểm soát DTO có cấu trúc ở tầng `application/` (lót đường Dashboard chỉ-đọc), I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden), Minor #1 (`docs sync`) — Aligning SP3 Crash Matrix with SP1 `skill_activation_grants`, Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment, Minor Findings, 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`), SP3-1 · Khóa wire v2 và mô hình miền, _apply() (+30 more)

## Knowledge Gaps
- **1 isolated node(s):** `super-brain2`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 5902 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **99 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `BrainError` connect `BrainError` to `Scope`, `rendering.py`, `time`, `_outbox_seq.py`, `test_apply_backup_mode.py`, `test_ledger.py`, `test_kernel_daemon.py`, `test_i4_rereview_remediation.py`, `PhysicalObjectId`, `ApplyJournal`, `permissions.py`, `ApprovalMessage`, `test_i4_r4_remediation.py`, `assert_not_skill_or_internal_target`, `KindRegistry`, `doctor_probes_sp2.py`, `os`, `KernelTx`, `_doctor_fix_wiring.py`, `PolicyStore`, `test_kernel_send_attempts.py`, `JsonValue`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_Env`, `_wire_handoff.py`, `inc2_native.py`, `_handoff_types.py`, `.at`, `._locked`, `Path`, `FakeClock`, `JobService`, `test_native_hook_config_schema.py`, `stat`, `_policy_approvals.py`, `continuity.py`, `test_signer_and_layer2_authority.py`, `early_policy_backup`, `run_gate`, `KernelBridge`, `KernelTx`, `enqueue_job`, `test_kernel_native_receipt_contract.py`, `canonical_json`, `os_adapters`, `privacy.py`, `DaemonDoctorRunner`, `doctor_entry.py`, `CallResult`, `test_t8_review_p01_r3_spellings.py`, `ProducerCaptureGap`, `test_kernel_lineage.py`, `KernelRecord`, `PrivacyFilter`, `KernelPolicyPort`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `OwnerSession`, `Store`, `test_i4_vanished_entry_walk.py`, `revision_conflict`, `SkillStore`, `ContentStore`, `open_runtime`, `test_durable.py`, `JobRecord`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `_settle_scenario`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `_owner_loop_queue.py`, `permissions.py`, `WriterLease`, `normalize_call`, `schema.py`, `Runtime`, `ErrorCode`, `test_remediation_i2_t3_lineage.py`, `StoreProposalAdapter`, `Path`, `LoopbackTransportError`, `test_capture_envelope_and_privacy.py`, `Inc2ChildProcess`, `test_remediation_c01_wal_admission.py`, `harness/_common.py`, `test_kernel_privacy.py`, `verify_backup`, `test_cas_gc.py`, `ProjectionHandler`, `LoopbackServer`, `Clock`, `_policy_accounting.py`, `test_remediation_c08_r6_root_itself.py`, `Scope`, `_run_restore_store`, `test_outbox_slot_ownership.py`, `_handoff_schema.py`, `submit_episode`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `FakeClock`, `_run_migrate_child`, `test_sp2_5_production_wiring.py`, `run_hook`, `bootstrap_entry.py`, `_skill_restore.py`, `storage/jobs.py`, `test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy`, `test_t8_review_p01_n01_linear.py`, `test_t8_review_w01_private_equivalence.py`, `require_aware_utc`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `InstalledMcpPipeSession`, `.claim_and_execute`, `test_remediation_c04_cas_shard_boundary.py`, `Intent`, `test_codex_remediation_c1_c3_i6_i9_m2`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals`, `make_operator_executor`, `Path`, `._retry_or_dead_letter`, `NativeHostReceipt`, `_posix_dev_ino_sim`, `_log_rotate.py`, `doctor_probes_sp2.py`, `test_doctor_fix_fail_closed_security_anti_fallback_and_lock_ordering`, `LoopbackTransportError`, `serve_config_path`, `_safe_hooks`, `test_i4_a1_a2_job_lifecycle.py`, `review_web_entry.py`, `inc3_crash_cases.py`, `AuthGate`, `Path`, `fake_link`, `.reconcile_skill_blocks`, `collect`, `_NonOwnerParentPermissions`, `read_restore_epoch`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `PolicySessionMixin`, `test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations`, `_doctor_reader.py`, `.reconcile_skill_blocks`, `test_kinds.py`, `test_cli_review_continue_and_operator_proposal_continue`, `_hook_adapter_bridge.py`, `classify_below_root_failure`, `AuthSnapshot`, `test_metadata_writes_on_a_full_disk_are_storage_full`, `_skill_schema.py`, `IdempotencyRow`, `test_t8_closure_wire.py`, `locks.py`, `verify_launch_checkout`, `verify_live_layer2_harness`, `Connection`, `durable.py`, `physical_checkout`, `Txn`, `test_codex_remediation_c3_i5_i11`, `pytest`, `FailingParentSync`, `Counter`, `plan_claude_bootstrap`, `test_outbox_r9_ack_cursor_bounds.py`, `WindowsPublisher`, `make_bootstrap_auth`, `_wire_catalog.py`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `sp2_crash_child.py`, `toml_tables.py`, `ToolCommand`, `_checkout_config.py`, `Ready`, `._rebind_live`, `KernelPrivacyScanner`, `OsAdapters`, `StoreKernelTx`, `test_t8_closure_privacy_r5_paths.py`, `operator_entry.py`, `test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage`, `test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race`, `verify_profile_tls_identity`, `_kernel_base.py`, `WorkspaceBinding`, `_explicit_owner_adapters`, `_decode`, `LedgerEntry`, `_check_chain_no_links`, `main`, `KernelIdempotencyStore`, `ports/skills.py`?**
  _High betweenness centrality (0.204) - this node is a cross-community bridge._
- **Are the 953 inferred relationships involving `BrainError` (e.g. with `Đã hoàn thiện trong kernel SP1 đợt 2` and `Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện`) actually correct?**
  _`BrainError` has 953 INFERRED edges - model-reasoned connections that need verification._
- **What connects `super-brain2` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Scope` be split into smaller, more focused modules?**
  _Cohesion score 0.039167142766457184 - nodes in this community are weakly interconnected._
- **Why does `ErrorCode` connect `ApplyJournal` to `Scope`, `rendering.py`, `time`, `_outbox_seq.py`, `test_apply_backup_mode.py`, `test_ledger.py`, `test_kernel_daemon.py`, `PhysicalObjectId`, `permissions.py`, `ApprovalMessage`, `test_i4_r4_remediation.py`, `assert_not_skill_or_internal_target`, `KindRegistry`, `doctor_probes_sp2.py`, `os`, `_doctor_fix_wiring.py`, `PolicyStore`, `test_kernel_send_attempts.py`, `JsonValue`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_Env`, `_wire_handoff.py`, `_handoff_types.py`, `.at`, `._locked`, `Path`, `FakeClock`, `JobService`, `test_native_hook_config_schema.py`, `stat`, `_policy_approvals.py`, `continuity.py`, `test_signer_and_layer2_authority.py`, `early_policy_backup`, `KernelBridge`, `KernelTx`, `enqueue_job`, `canonical_json`, `os_adapters`, `privacy.py`, `DaemonDoctorRunner`, `doctor_entry.py`, `CallResult`, `test_t8_review_p01_r3_spellings.py`, `ProducerCaptureGap`, `test_kernel_lineage.py`, `KernelRecord`, `PrivacyFilter`, `KernelPolicyPort`, `OwnerSession`, `Store`, `test_i4_vanished_entry_walk.py`, `revision_conflict`, `test_m1_incomplete_journal_drift_permissions_deep_health_and_cross_owner_checkout_isolation`, `ContentStore`, `open_runtime`, `test_durable.py`, `JobRecord`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `_settle_scenario`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `test_kernel_receipts.py`, `_owner_loop_queue.py`, `permissions.py`, `WriterLease`, `normalize_call`, `schema.py`, `Runtime`, `ErrorCode`, `test_remediation_i2_t3_lineage.py`, `StoreProposalAdapter`, `Path`, `LoopbackTransportError`, `test_capture_envelope_and_privacy.py`, `test_remediation_c01_wal_admission.py`, `harness/_common.py`, `test_kernel_privacy.py`, `verify_backup`, `test_cas_gc.py`, `perform_socket_readiness_probe`, `ProjectionHandler`, `LoopbackServer`, `Clock`, `_policy_accounting.py`, `_ArbiterTestSession`, `test_remediation_c08_r6_root_itself.py`, `Scope`, `_run_restore_store`, `test_outbox_slot_ownership.py`, `_handoff_schema.py`, `submit_episode`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `FakeClock`, `test_sp2_5_production_wiring.py`, `run_hook`, `bootstrap_entry.py`, `test_privacy_canary_absent_from_durable_and_observed_outputs`, `storage/jobs.py`, `test_expired_and_queued_past_deadline_operator_requests_do_not_mutate_policy`, `test_t8_review_w01_private_equivalence.py`, `require_aware_utc`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `.claim_and_execute`, `test_remediation_c04_cas_shard_boundary.py`, `store_rows`, `Intent`, `test_codex_remediation_c1_c3_i6_i9_m2`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals`, `Path`, `BrainError`, `NativeHostReceipt`, `_log_rotate.py`, `doctor_probes_sp2.py`, `test_doctor_fix_fail_closed_security_anti_fallback_and_lock_ordering`, `LoopbackTransportError`, `serve_config_path`, `test_i4_a1_a2_job_lifecycle.py`, `review_web_entry.py`, `inc3_crash_cases.py`, `AuthGate`, `fake_link`, `.reconcile_skill_blocks`, `_NonOwnerParentPermissions`, `read_restore_epoch`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `PolicySessionMixin`, `_doctor_reader.py`, `.reconcile_skill_blocks`, `test_kinds.py`, `test_cli_review_continue_and_operator_proposal_continue`, `_hook_adapter_bridge.py`, `classify_below_root_failure`, `AuthSnapshot`, `test_metadata_writes_on_a_full_disk_are_storage_full`, `test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards`, `_skill_schema.py`, `IdempotencyRow`, `test_t8_closure_wire.py`, `TransportTemplate`, `locks.py`, `verify_launch_checkout`, `Connection`, `durable.py`, `physical_checkout`, `Txn`, `pytest`, `FailingParentSync`, `Counter`, `test_outbox_r9_ack_cursor_bounds.py`, `WindowsPublisher`, `make_bootstrap_auth`, `_wire_catalog.py`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `sp2_crash_child.py`, `toml_tables.py`, `ToolCommand`, `_checkout_config.py`, `Ready`, `test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access`, `OsAdapters`, `test_t8_closure_privacy_r5_paths.py`, `operator_entry.py`, `test_missing_snapshot_delivery_through_real_shim_is_labeled_and_preserves_lineage`, `test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race`, `test_writable_shim_observes_commit_unknown_before_release`, `verify_profile_tls_identity`, `_kernel_base.py`, `WorkspaceBinding`, `_explicit_owner_adapters`, `_decode`, `LedgerEntry`, `main`, `KernelIdempotencyStore`, `ports/skills.py`?**
  _High betweenness centrality (0.090) - this node is a cross-community bridge._
- **Are the 1278 inferred relationships involving `ErrorCode` (e.g. with `Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`)` and `Global Constraints`) actually correct?**
  _`ErrorCode` has 1278 INFERRED edges - model-reasoned connections that need verification._
- **Should `rendering.py` be split into smaller, more focused modules?**
  _Cohesion score 0.05962732919254658 - nodes in this community are weakly interconnected._