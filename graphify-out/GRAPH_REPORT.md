# Graph Report - swarm-sp4-core-builder-593e7ef8  (2026-12-07)

## Corpus Check
- 765 files · ~1,614,687 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .lock 1)

## Summary
- 21348 nodes · 90269 edges · 460 communities (348 shown, 112 thin omitted)
- Extraction: 76% EXTRACTED · 24% INFERRED · 0% AMBIGUOUS · INFERRED: 21791 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `bae6d036`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- _outbox_io.py
- load_catalog
- GuardedReviewRunner
- create_store_backup
- errno
- test_r2_02_restore_between_copies_is_never_committed_as_fresh
- CaptureBatchCommand
- reopen_kernel_job_runtime
- OsAdapters
- AuthSnapshot
- ApplyJournal
- test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning
- KindRegistry
- storage/_skill_review_store.py
- _snapshot_root_tree
- KernelIdempotencyStore
- test_i4_r7_remediation.py
- Path
- UsageRecord
- SkillService
- test_runtime.py
- PhysicalObjectId
- core/kernel.py
- ResourceDigest
- approvals.py
- os_adapters
- test_i4_owner_thread_remediation.py
- classify_proposal_risk
- CallResult
- sp4_promotion_fixtures.py
- bootstrap_templates.py
- verify_backup
- CallContext
- _skill_review_preflight.py
- SkillRevisionView
- inc2_native.py
- Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)
- ._locked
- OutboxPermissionsPort
- SkillRestoreStageHook
- InstalledEnv
- test_signer_and_layer2_authority.py
- JobRecord
- run_gate
- test_i4_vanished_entry_walk.py
- FixtureKernelDomain
- LineageRef
- test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent
- test_kernel_native_receipt_contract.py
- SignerEnrollment
- open_cloned_runtime
- _privacy_rules.py
- DaemonDoctorRunner
- test_paths.py
- test_capture_envelope_and_privacy.py
- test_gate_receipt.py
- test_t8_review_p01_r3_spellings.py
- _run_main
- test_i4_r3_remediation.py
- review_profile.py
- test_t9_gate_job_drain.py
- PrivacyFilter
- test_ledger.py
- InstalledServeProcess
- HttpFramingError
- OwnerLoop
- _observe_raw_file_io
- test_cas.py
- Connection
- bootstrap_templates.py
- SkillRevisionView
- _skill_schema.py
- test_kernel_receipts.py
- handoff_service.py
- test_durable.py
- _doctor_reader.py
- kernel_job_service
- reopen_kernel_job_runtime
- test_i4_r7_leased_payload_settlement.py
- execute_prepared_review
- execute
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
- run_hook
- parse_json
- normalize_call
- PolicySkillReviewMixin
- _wire_handoff.py
- KernelRecord
- DataRoot
- SkillRef
- Inc2ChildProcess
- test_remediation_c01_r4_reading_leftovers.py
- crash_cases.py
- test_kernel_privacy.py
- test_t8_closure_privacy.py
- test_cli_review_continue_and_operator_proposal_continue
- reopen_kernel_job_runtime
- 1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`)
- test_gate_time_budget.py
- _policy_skill_review_restore.py
- Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan
- LoopbackServer
- test_remediation_c08_gate_environment.py
- test_t9_libproc_client_pid.py
- test_doctor_cli.py
- _ArbiterTestSession
- test_remediation_c08_r6_root_itself.py
- test_t8_review_w01_canonical_reuse.py
- _drive
- test_reducers_reject_fenced_mismatches_on_retry_terminal_and_settled_without_mutating_rows
- FixturePromotionStore
- re
- test_t8_closure_normalize.py
- test_win32_job_object_lifecycle_and_non_win32_graceful_noop
- test_kernel_job_worker.py
- PolicyView
- test_outbox_durability_and_limits.py
- PermissionGuard
- daemon_entry.py
- utc_timestamp
- inc3_i34_crash_cases.py
- test_operator_doctor_report_state_change_between_phase1_and_phase3
- storage/test_remediation_i2_os01.py
- ArtifactSendAttempt
- ApprovalMessage
- PolicyAccountingMixin
- worker_rules.py
- test_t8_closure_privacy_r2_gates.py
- _log_rotate.py
- FsInfo
- inc2_native_owner.py
- test_t8_review_w01_private_equivalence.py
- .reconcile_skill_blocks
- test_remediation_i2_t4a.py
- _skill_ops.py
- test_t8_closure_privacy_r2_gates.py
- submit_episode
- test_t9_checkout_spelling.py
- _safe_hooks
- _policy_skills.py
- _handoff_schema.py
- SkillReviewService
- review_input.py
- test_remediation_c08_r2_real_probe.py
- test_owner_driver_non_release_error_quiesced_and_timeout_logging
- recheck_before_send
- test_t8_review_r01_path_enforcement.py
- test_i4_r8_doctor_integrity_settle.py
- ContentStore
- test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race
- test_i3_1_review_regressions.py
- seed_principal_and_credential
- init_store
- test_i2_close_01_canonical_compat.py
- _posix_dev_ino_sim
- WorkspaceBinding
- StoreKernelTx
- test_bounded_worker.py
- process_started_at_for_pid
- create_bootstrap_proposal
- SshSigVerifier
- collect
- test_outbox_r8_migration_and_limits.py
- stdio.py
- migrate_database
- acquire_writer
- Kế hoạch trích xuất Super-brain2
- init_store
- .value
- IdGenerator
- test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals
- Intent
- test_remediation_c04_cas_shard_boundary.py
- 1. Summary & Changes Implemented
- Path
- test_imports.py
- _pinned_perm_check.py
- _ControllableOffsetClock
- digest_tree
- new_id
- _remove_gate_worktree
- _NonOwnerParentPermissions
- ProducerCaptureGap
- tighten_data_root_permissions
- WindowsPublisher
- test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths
- .test_shutdown_drains_with_one_grace_and_closes_transport
- test_remediation_c04_r8_backup_files.py
- Path
- PolicySessionMixin
- test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations
- core/errors.py
- LoopbackTransportError
- prepare_review_job
- ._check
- inc2_installed_env
- toml_tables.py
- SkillReviewStorePort
- inc3_i34_crash_child.py
- test_pre_job_fault_kills_and_reaps_suspended_process
- Path
- test_native_hook_config_schema.py
- SP1 đợt 2 · Các quyết định triển khai đề xuất
- digest_bytes
- Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)
- test_sp2_daemon_leased_attempt_retry.py
- inc2_t8_child.py
- assert_promotion_state_unchanged
- The lenses
- The lenses
- The lenses
- OwnerLoop
- test_stage2_round6_event_refs_digest_tokens_strenum_and_clone
- with
- test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards
- NativeHostReceipt
- Path
- test_t8_closure_wire.py
- _drive
- _make_unpinned_os
- Trace
- inc4_crash_cases.py
- Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native
- test_windows_r20_f1_f2_authority_and_sync_durability
- test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning
- _hook_adapter_bridge.py
- gate-windows-worker
- _ScandirStatEntryProxy
- test_t8_closure_privacy_r5_shapes.py
- test_i4_a1_a2_job_lifecycle.py
- _continuity_schema.py
- test_t8_review_p01_n01_linear.py
- AsyncThunkNotifier
- test_pin_checked_before_any_http
- os/workspaces.py
- ports/skill_review.py
- SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive
- ports/skills.py
- RealPytestRunner
- map_os_error
- _AdmittedOwnerSession
- run_sp2_doctor_probes
- contextlib
- MockTlsServer
- test_t8_closure_privacy_r4_literals.py
- _key
- _same_key_run
- test_s2_r19_f2_receipt_batch_post_replace_inspect_and_inplace_edit
- .get_proposal
- Super-brain2 Parallel Development Implementation Plan
- 2026-11-26-sp3-skill-loop.md
- steps
- harness/__init__.py
- pytest
- .on_stage_store
- test_a_retry_in_a_new_process_syncs_cas_before_the_ref
- os_adapters
- gate-macos-aggregate
- sqlite_error
- BrainError
- .path
- test_win32_failed_child_setup_releases_owned_resources
- Phát hiện
- Phát hiện cần xử lý
- datetime
- worker
- test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order
- review_web_entry.py
- test_r55_pinned_file_permission_helpers
- test_t8_closure_prequeue.py
- test_snapshot_process_parents_fails_closed_without_no_more_files
- open_session
- portability
- _wire_catalog.py
- test_outbox_r9_ack_cursor_bounds.py
- OsAdapters
- test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper
- host_version.py
- Phát hiện
- test_stop_before_ready_does_not_depend_on_background_event_conversion
- GIT_CONFIG_COUNT
- winacl.py
- test_doctor_snapshot_groups_and_durability_tier
- verify_enrolled_signer_signature
- _BusyLock
- FailingParentSync
- test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access
- _handoff_types.py
- test_t8_closure_privacy_r3_casefold.py
- inc3_crash_cases.py
- windows
- _skill_delivery_store.py
- continuity_refresh_handler
- SP2 Host Capture Matrix, Budgets & Coordinated Schema/Crash Contract (O2/O9 Baseline)
- test_any_exception_from_the_real_probe_is_a_reason
- test_socket_configuration_failure_releases_slot_before_tls_and_next_connection_succeeds
- retry-safe-sqlite-migration-check
- test_remediation_i2_t3_privacy.py
- _StoreSideEffects
- gate-windows-aggregate
- matrix
- with
- test_mcp_session_finish_fails_when_descendant_holds_stderr
- _kernel_approval.py
- Stage-2 Round-7 Fix Notes (`@codex-reviewer` `#82`: F1–F6, M1–M2)
- Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7
- Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3
- Review vòng 5 (đóng) · Plan SP1 đợt 2
- test_slow_header_exact_deadline_boundary_cases
- SP4 Owner-Locked §19 Decisions, Digests & Runtime Interfaces (`2026-12-07`)
- gate
- gate-macos-worker
- on
- env
- scope
- on
- _proposal_codec.py
- FakeClock
- test_r5_f7_zero_budget_drain_skips_blocking_stdout_stderr_close
- _arm_cancel_on_delivery
- test_gate_serial_phase.py
- evaluate_takeover_edit_gate
- test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed
- test_deadline_cleanup_probe_rejects_pre_resume_timeout
- _skill_review_lifecycle.py
- _FailOnSecondWriteBuffer
- Kết quả O11a qua OpenRouter
- test_s2_r11_bounded_io_close_lock_contention_and_deadline_start
- Fix Note · Review độc lập SP3-0 (F1–F6)
- LedgerEntry
- MonkeyPatch
- AGENTS.md
- CLAUDE.md
- SkillResourceMetaView
- _SilentRequestParser
- WorkspaceBinding
- super-brain2
- _RetryLane
- test_t8_closure_privacy_r5_paths.py
- _Gate
- Bàn giao SP1 đợt 1: nền tảng storage
- Báo cáo re-review độc lập SP3-0 vòng 5
- test_s2_r9_bounded_io_and_m1_resume_deadline
- JsonValue
- _run_doctor_fix_offline
- SP3-6 Codex Round 18 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts
- Báo cáo re-review độc lập SP3-0 vòng 7
- _daemon
- register_outbox_dir_sync
- SP3-0 · Fix note sau review toàn bộ SP3
- _is_link
- _fail_terminal_once
- assets.py
- is_seq_acked_in_pages
- ErrorCode
- _ItemQueue
- test_r59_posix_confined_enotdir_and_full_path_errors
- Báo cáo re-review độc lập SP3-0 vòng 4
- ._apply_two_stage
- _OwnerHold
- Stage-2 Round-9 Fix Notes (`@codex-reviewer` `#119`: F1–F5, M1)
- O11c · Cửa sổ công việc Super-brain2
- Báo cáo re-review độc lập SP3-0 vòng 6
- _LegacyV1ProviderProjection
- _BeforeAcquireLock
- cap_database
- workspace_transition_matches
- _DoctorOwnerSession
- ReservationPhase
- _CommandQueue
- _RawPosixEnoentOSError
- test_s2_r13_f5_bounded_io_cutoff_beats_overflow_decode_and_custom_comm
- test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff
- WorkerFailure
- 5. Phân loại lỗi, redaction và quy tắc stop/cleanup
- Review trước triển khai · SP1 đợt 2
- Báo cáo re-review độc lập SP3-0 vòng 8
- parse_v4_page_refs
- trusted_tmp
- test_t9_r05_win32_job_pids_cap_break_on_large_assigned_count
- tls_pair
- _slow_ident_wrap
- test_s2_r9_m1_full_resume_past_deadline
- _require_strict_positive_int
- SkillDeliveryHeaderView
- .rebuild_projections
- _build_two_thread_k32

## God Nodes (most connected - your core abstractions)
1. `BrainError` - 2350 edges
2. `ErrorCode` - 1514 edges
3. `JsonValue` - 977 edges
4. `os_adapters()` - 834 edges
5. `OsAdapters` - 722 edges
6. `FakeClock` - 687 edges
7. `digest_bytes()` - 594 edges
8. `canonical_json()` - 385 edges
9. `new_id()` - 345 edges
10. `seed_principal_and_credential()` - 331 edges

## Surprising Connections (you probably didn't know these)
- `3.2 `policy.db` `v11` (`POLICY_V11_MIGRATION`) & Restore` --references--> `SkillReviewPolicyRestoreStageHook`  [INFERRED]
  docs/notes/2026-12-07-sp4-decisions-locked.md → src/superbrain/storage/_policy_skill_review_restore.py
- `I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash` --references--> `ApplyJournal`  [INFERRED]
  docs/superpowers/plans/2026-11-18-sp1-increment3-review-apply.md → src/superbrain/core/proposals.py
- `Mã trạng thái và stage lỗi chuẩn` --references--> `AuthGrantStamp`  [INFERRED]
  docs/design/sp1-increment2-native-checklist.md → src/superbrain/core/_kernel_daemon.py
- `Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment` --references--> `SkillResourceInput`  [INFERRED]
  docs/reviews/2026-12-05-sp3-6-codex-r2-fix-note.md → src/superbrain/ports/skills.py
- `9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment` --references--> `SkillResourceInput`  [INFERRED]
  docs/reviews/2026-12-05-sp3-6-codex-r3-fix-note.md → src/superbrain/ports/skills.py

## Import Cycles
- 2-file cycle: `src/superbrain/storage/_handoff_delivery.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_delivery.py`
- 2-file cycle: `src/superbrain/storage/_handoff_reads.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_reads.py`
- 2-file cycle: `src/superbrain/storage/_handoff_apply.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_apply.py`
- 2-file cycle: `src/superbrain/storage/_handoff_mutations.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_mutations.py`
- 2-file cycle: `src/superbrain/storage/_handoff_headers.py -> src/superbrain/storage/handoffs.py -> src/superbrain/storage/_handoff_headers.py`
- 2-file cycle: `src/superbrain/application/_handoff_prepare.py -> src/superbrain/application/handoff_service.py -> src/superbrain/application/_handoff_prepare.py`
- 2-file cycle: `src/superbrain/application/_handoff_render.py -> src/superbrain/application/handoff_service.py -> src/superbrain/application/_handoff_render.py`
- 2-file cycle: `src/superbrain/ports/_handoff_state_types.py -> src/superbrain/ports/_handoff_types.py -> src/superbrain/ports/_handoff_state_types.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc3_i34_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/inc4_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `tests/support/crash_cases.py -> tests/support/sp2_crash_cases.py -> tests/support/crash_cases.py`
- 2-file cycle: `src/superbrain/composition/_daemon_serve_config.py -> src/superbrain/composition/daemon_entry.py -> src/superbrain/composition/_daemon_serve_config.py`
- 2-file cycle: `src/superbrain/composition/_daemon_session.py -> src/superbrain/composition/_daemon_session_work.py -> src/superbrain/composition/_daemon_session.py`
- 2-file cycle: `src/superbrain/application/_approvals_actions.py -> src/superbrain/application/approvals.py -> src/superbrain/application/_approvals_actions.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_ops.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_work.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_server.py -> src/superbrain/cli_api/_loopback_server_flow.py -> src/superbrain/cli_api/_loopback_server.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_connect.py -> src/superbrain/cli_api/loopback.py -> src/superbrain/cli_api/_loopback_connect.py`
- 2-file cycle: `src/superbrain/application/_owner_loop_queue.py -> src/superbrain/application/owner_loop.py -> src/superbrain/application/_owner_loop_queue.py`

## Communities (460 total, 112 thin omitted)

### Community 0 - "_outbox_io.py"
Cohesion: 0.04
Nodes (81): 2. Sibling sweep, 3. Lens table, Optimization phụ trợ cho `SP2-V10-03` (`outbox.py`), Tóm Tắt Khắc Phục V1–V5 và W1–W4, OutboxPermissionsPort, register_outbox_permissions(), ack_page_filename(), _advance_watermark() (+73 more)

### Community 1 - "load_catalog"
Cohesion: 0.04
Nodes (40): Endpoint, load_catalog(), FakeClock, test_call_prepares_body_before_connect_and_sends_only_after_identity(), test_connection_budget_includes_slow_handshake_without_consuming_tool_budget(), identity_drip_handler(), slow_connect_handler(), tool_drip_handler() (+32 more)

### Community 2 - "GuardedReviewRunner"
Cohesion: 0.03
Nodes (138): 1. Baseline đã ghim và môi trường đo, 2. Ma trận hồ sơ host O9 và NativeHostReceipt *(bản chụp lịch sử 2026-12-05 — xem receipt hiện hành tại [2026-12-06 §4](2026-12-06-sp4-0-o9-cleanup-hardening.md#4-per-profile-o9-verdicts-win32-observer-sp4-o9-local-observer-v1))*, 3. Đề xuất quyết định §19 (trạng thái: `proposed`), 4. Phạm vi sẵn sàng, điểm chờ SP3 và thiếu hụt bằng chứng, 5. Locked Owner Decisions (`2026-12-07` — Superseded `proposed` §19 Status), 5. Tự kiểm 11 Review Lens cho SP4-0, Bằng chứng còn thiếu (Backlog sau SP4-0), SP4-0 · Hồ sơ host O9, NativeHostReceipt và Đề xuất Quyết định §19 (+130 more)

### Community 3 - "create_store_backup"
Cohesion: 0.04
Nodes (99): IntentKind, prune_backups(), _rename(), default_expiry(), expire_due(), ExpiryReport, RetentionPolicy, clock() (+91 more)

### Community 4 - "errno"
Cohesion: 0.32
Nodes (4): _enospc(), test_directory_sync_on_a_full_disk_is_storage_full(), test_metadata_writes_on_a_full_disk_are_storage_full(), _full_for()

### Community 5 - "test_r2_02_restore_between_copies_is_never_committed_as_fresh"
Cohesion: 0.07
Nodes (34): _is_under(), _faulty_snapshot(), _check(), _drain_owner(), _fresh_checkout(), _m1_probe(), _r201_setup(), _r202_run() (+26 more)

### Community 6 - "CaptureBatchCommand"
Cohesion: 0.05
Nodes (57): raw(), _raw_tls_post_after_identity(), _ev_dict(), _get_health(), _iso(), _open_persisted_loopback_transport(), _owner(), _publish_auth_overlay() (+49 more)

### Community 7 - "reopen_kernel_job_runtime"
Cohesion: 0.01
Nodes (131): 2. Sibling Sweep, Thứ tự thực hiện 6a–6b, build_registration(), create_daemon_owner_loop(), DaemonTestHooks, ToolCommand, RecoveryCounts, _artifact_args() (+123 more)

### Community 8 - "OsAdapters"
Cohesion: 0.04
Nodes (81): 1. Ma trận Restore đa kho & Epoch (`SP3-2`, ca §20 số 83, 84, 96), 1.3 Kiểm kê điểm nối (seam) trên SP2-5 (`6cba78a`) và hai mở rộng cần cho SP3, Finding `#2` [Critical] — Monotonic Policy Accounting, `(job_id, attempt)` Scope/Epoch Validation & Collision-Safe Policy Restore, R2-01 · P1 · Thu hồi chủ động skill không hết hạn qua mọi thứ tự restore, R3-01 · P1 · Chặn phục vụ skill sau disaster recovery khi thiếu `policy.db` sống, 3. Important #1 (I4/I11 + R1 Upgrade & `NULL` Budget) — `STORE_V13` + `NULL` Budget Replay, 2. P1 (I9) — Both-Store Live Version Fences (`restore.py`) & Matrix / Frozen Binary Alignment, 2. P1 (I9) — Readable Wrong-`store_id` & `UNSUPPORTED_VERSION` Rejection Under `allow_corrupt_live=True` and CLI `--preview` (+73 more)

### Community 9 - "AuthSnapshot"
Cohesion: 0.03
Nodes (22): Kernel daemon, offline migrate và đường request (SP1 đợt 2, Task 8.1–8.2), _dispatch(), dispatch(), KernelDispatcher, KernelToolDomain, submit_episode_scope(), verify_effective_mcp_auth(), authorize_call_against_snapshot() (+14 more)

### Community 10 - "ApplyJournal"
Cohesion: 0.04
Nodes (124): I3-2 · `ChangeProposal`, hợp nhất file dùng chung và publish theo `ApplyJournal`, _is_applied_rollback_journal(), _project_missing_turns(), _record_failed_journal(), _save_recovery_marker(), _settle_case93_ended_grant(), _validate_turn_approval(), _verify_applied_on_disk() (+116 more)

### Community 11 - "test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning"
Cohesion: 0.02
Nodes (29): _install_acl_write_spies_r30(), test_r24_02_secure_directory_pins_handle_identity_before_acl_write(), _spy_chmod(), _spy_fchmod(), _spy_set_handle(), _spy_set_named(), test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning(), _spy_secure_dir() (+21 more)

### Community 12 - "KindRegistry"
Cohesion: 0.02
Nodes (120): Cách đọc bảng, Quyết định chốt trong plan này, Review vòng 3, Task 11: Policy store, đối chiếu intent, `trust_generation` và khởi động runtime, Task 8: Entry kind có kiểu, ledger, transaction, projection, PolicySource, check_handlers(), with_defaults() (+112 more)

### Community 13 - "storage/_skill_review_store.py"
Cohesion: 0.06
Nodes (28): Finding `#3` [Important] — Auto-Scan W2 Eligibility After `discarded` & Starvation-Free Keyset Pagination, Stage-2 R3 Minors (`Fixed Here`), InvocationState, SkillReviewMarkerRow, SkillReviewSlotRow, SkillReviewWindowRow, SkillReviewStoreAdapter, decode_marker() (+20 more)

### Community 14 - "_snapshot_root_tree"
Cohesion: 0.04
Nodes (53): 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits), 3.2 Final GREEN & Static Checks (strictly after final edit `_kernel_skills.py` & restorations), 3.3 4 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically on its target assertion, restored & re-verified PASS), 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, SP3-6 Codex Round 10 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 2. R11-02 · P2 (R9-03) — Root Entry-Type Snapshot, `_UnreadableTarget`, & Non-Mount Reparse Classification (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits), 3.2 Final GREEN & Static Checks (strictly after final edit & restorations) (+45 more)

### Community 15 - "KernelIdempotencyStore"
Cohesion: 0.05
Nodes (13): _trace_lookup(), _CallableMonotonicClock, _MutableRequestAuthState, _verify_domain_pair(), _lookup(), KernelBlobStager, KernelIdempotencyStore, _after() (+5 more)

### Community 16 - "test_i4_r7_remediation.py"
Cohesion: 0.09
Nodes (38): _grant_wide_access(), _clean_subtree(), _patch_scandir_entry_stat(), _raise_not_found_variant(), _reparse_file_stat(), _subtree(), test_r7_adapter_problems_survives_vanish_and_recreate(), test_r7_control_existing_not_found_with_denied_lstat_still_fails_closed() (+30 more)

### Community 17 - "Path"
Cohesion: 0.04
Nodes (61): aggregate_partition_receipts(), _worker_source_clean(), _assert_observed_worker_reads(), _build_r42_binding_fixture(), _create_cyclic_link_pair(), _forbidden_io_events(), _make_dir_link(), _make_worker_attempt() (+53 more)

### Community 18 - "UsageRecord"
Cohesion: 0.06
Nodes (29): UsageRecord, UsageReservation, JobHandlerError, _failing_continuity_handler(), handler(), _handler_a(), direct_handler(), slow_handler() (+21 more)

### Community 19 - "SkillService"
Cohesion: 0.05
Nodes (40): C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of`, C3 — Resource `executable` loss on text-only `skill_patch` & denylist risk classifier gaps, C5 — Unwired startup activation reconciliation & incomplete `skill_activation_grants` authority fences, Critical Findings, I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden), I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions, I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`), Important Findings (+32 more)

### Community 20 - "test_runtime.py"
Cohesion: 0.10
Nodes (32): assert_refused_before_creating(), lose_the_data_store(), raising(), test_close_is_ordered_and_idempotent(), spy(), close(), test_failed_close_keeps_the_writer_lock(), test_failed_open_releases_lease() (+24 more)

### Community 21 - "PhysicalObjectId"
Cohesion: 0.05
Nodes (59): S2-11 O9 Output Contract (`#172` Important: Byte/SHA Parity on Stream Persistence & Claude Deadline Child Output Check), S2-12 Exclusive Write Cleanup (`#181` Important: Ownership-Verified Rollback Deletion), S2-12 O9 Output Contract (`#181` Important: Probe Physical-ID/Raw-Bytes Parity & Runner Vanished-File Fail-Closed), S2-15 F3 (`#241` #3 Important `Output Ownership`: Fail-Closed Directory Teardown & Kernel Handle-Verified Deletions), S2-16 F2 (`#252` #2 Important `Output Ownership`: Kernel Handle-Pinned Exclusive Credential Staging Without Pathname `os.open`), S2-19 F2 (`#285` #2 Important `Crash between two durable steps` & `The world outside the daemon`: Immediate Batch Rollback Intent, Held No-Write Backup Handles, & Verified Target Guard), S2-20 F1 (`#289` #1 Important `Concurrency, shutdown and cutoffs` & `The world outside the daemon`: Single-Close Ownership of Win32 Backup Handle `ro_h`), S2-2 F5 (`GuardedReviewRunner` Pre-Existing Stale / Symlinked `review_output.json`) (+51 more)

### Community 22 - "core/kernel.py"
Cohesion: 0.02
Nodes (76): SystemClock, SystemMonotonicClock, DoctorFixTicket, _cutoff_from_payload(), _decode_summary_and_sources(), parse_fix_request_body(), is_idempotency_expired(), guess_mime() (+68 more)

### Community 23 - "ResourceDigest"
Cohesion: 0.09
Nodes (45): record_read_acks(), ResourceDigest, is_verified_l1_send(), ReadAckInput, clock(), _count_rows(), _desc(), _expect_err() (+37 more)

### Community 24 - "approvals.py"
Cohesion: 0.06
Nodes (32): I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`, 3.1 Clean Commit 1 Gate Archived in `pre_mutant_r22.log` (`86d90192969d66a2c2fb6260c8729055e8e9cc2d`), 3.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r22.log`), 3. Verification Summary & Detached-Worktree Mutation Receipts, _commit_proposal_action(), _prepare_enroll(), _prepare_proposal_action(), _prepare_restore() (+24 more)

### Community 25 - "os_adapters"
Cohesion: 0.03
Nodes (87): OutboxSpool, test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap(), _ack(), _bucket_keys(), _enqueue_hook(), _has_v4_artifact(), _invoke_stream_op(), _legacy_probe_script() (+79 more)

### Community 26 - "test_i4_owner_thread_remediation.py"
Cohesion: 0.05
Nodes (42): _call_report(), _BlockingPermissions, _doctor_job_states(), _f3_setup(), _post_operator(), _r9_abort_tcp(), _r9_faulty_server(), _r9_read_http_request() (+34 more)

### Community 27 - "classify_proposal_risk"
Cohesion: 0.05
Nodes (39): 4. Canonical Batch Promotion Manifest: `spec_locked` vs `pending_§19`, Stage-1 F3 (Lens 6: Full-identifier approval & live precondition recheck for `apply_default_switch`), Stage-2 Round-3 F1 (Lens 3, 6, 10: Wire round-trip approval canonical ordering), Stage-2 Round-3 F2 (Lens 4, 6: Clear stale `project_heads` upon promotion & check `rec.scope is SkillScope.PROJECT`), Stage-2 Round-3 F3 (Lens 4, 6, 8: `propose_variant_merge` caller authority & source eligibility before diff/storage), Stage-2 Round-3 F4 (Lens 4, 7, 10: Quarantine must beat `no_longer_eligible` on Delivery retry), Stage-2 Round-3 F6 (Lens 6, 10: Independent uniqueness of `served_receipt_id`, `read_ack_id`, & non-empty `task_id`), Stage-2 Round-3 F7 (Lens 4, 6, 7: Default-switch blocks `executable`/`command_reference` metadata) (+31 more)

### Community 28 - "CallResult"
Cohesion: 0.05
Nodes (16): KernelDeadlineCoordinator, _coerce_scope_key(), _deliver_settled(), enter_commit(), invoke_response_callback(), make_checked_error(), _make_response_thunk(), _run() (+8 more)

### Community 29 - "sp4_promotion_fixtures.py"
Cohesion: 0.04
Nodes (95): 7. TDD RED, Gates & Self-Contained Behavioral Mutation Receipts, 8. Review Remediation Fix Notes (3-Part Notes) & 11-Lens Check, Stage-2 Round-10 F4 (Lens 4, 7, 8: LIFO balanced-stack inline wrapper scanner for nested bold & triple underscore `___`), Stage-2 Round-11 Fix Notes (`@codex-reviewer` `#146`: Imp #1–#4, M1), Stage-2 Round-11 Imp #2 (Lens 4, 10: Paragraph/block-bounded inline delimiter scanning in `_iter_inline_blocks`), Stage-2 Round-11 Imp #3 (Lens 5, 7, 10: O(N) zero-slice in-place wrapper masking with fail-closed nesting cap `_MAX_WRAPPER_PASSES = 6`), Stage-2 Round-11 M1 (Lens 7, 10: Anchor `FAILED ...::{node}` match in `_verify_call_failures`), Stage-2 Round-12 Fix Notes (`@codex-reviewer` `#150`: Imp #1–#5, M1) (+87 more)

### Community 30 - "bootstrap_templates.py"
Cohesion: 0.09
Nodes (21): AdapterBootstrapPlanner, _adopt_legacy(), BootstrapPlan, BootstrapTargetPlan, build_capture_hook_command(), _capture_handler(), _check_chain_no_links(), _checkout_capture_paths() (+13 more)

### Community 31 - "verify_backup"
Cohesion: 0.09
Nodes (23): _fail(), _has_table(), _high_water(), _integrity(), _open_snapshot(), _query(), _roots(), _schema_info() (+15 more)

### Community 32 - "CallContext"
Cohesion: 0.03
Nodes (47): 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 2 (P1) — `prepare_task` Privacy Filtering on `description` Before Goal Blob Staging, child(), observe(), PreparedEffect, _prepare_get_artifact() (+39 more)

### Community 33 - "_skill_review_preflight.py"
Cohesion: 0.11
Nodes (22): Finding `#7` [Minor] — Multi-Segment Exposure Deduplication & `filtered handoff` Doc Scope Alignment, Stage-2 R2 `#6` [Important] — Unified Concurrent `REVISION_CONFLICT` Resolution Across Direct & MCP Admission, Stage-2 R3 `#5` [Important] — Full Marker Kind/Scope/Binding/Revision & Terminal Job-State Checks in Conflict Resolver, _eval_active_slot(), _match_active_slot_outcome(), _match_terminal_slot_outcome(), resolve_admission_revision_conflict(), SkillReviewAdmissionResult (+14 more)

### Community 34 - "SkillRevisionView"
Cohesion: 0.05
Nodes (36): I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage, I5 — Selection vs Delivery & Commit Eligibility Divergence, skill_proposal_json(), _expected_activation_digests(), _is_project_repo_policy_active(), _validate_skill_activation_approval(), _delivery_eligibility_reason(), _has_active_project_fork() (+28 more)

### Community 35 - "inc2_native.py"
Cohesion: 0.12
Nodes (43): test_t9_r03_strict_owner_parsers_and_terminal_facts_consistency(), test_t9_r03_tool_scope_symmetry_and_d8_terminal_shape(), _check_physical_path(), EvidenceIndex, _is_link_or_reparse(), _load_verified_artifacts(), _opt_port(), _opt_pos_int() (+35 more)

### Community 36 - "Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)"
Cohesion: 0.04
Nodes (77): Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`), S2-11 F2 (`#172` Important: Pre-Import Code Snapshot, Fail-Closed Missing SHAs, `.pyc` Freshness, & `main()` Locking), S2-12 F2 (`#181` Important: Pre-Import `src/superbrain/**/*.py` Snapshot, `.pyc` Compiled-Code Parity, & `.pyc` Cache Pinning), S2-13 F4 (`#202` Important `F2`: `co_exceptiontable` Parity, Pre-Import `.pyc` Deletion Detection & External `PYTHONPYCACHEPREFIX` Pinning), S2-15 F4 (`#241` #4 Important `F2`: Fail-Closed Pre-Import `sys.modules` Guard, All 6 `.pyc` Variants & `opt_level=0`), S2-15 M7 (`#241` #7 Minor `S2-10`: Multi-Target Batch Receipt Rollback & Symlink Destination Refusal), S2-16 F4 (`#252` #4 Important `F2`: `__ABSENT__` `.pyc` Sentinel Tracking & `__main__` `sys.dont_write_bytecode = True`), S2-16 M7 (`#252` #7 Minor & Relative `out_dir` Anchoring: Symlink/Traversal Guards & Chained Rollback Errors in `main()`) (+69 more)

### Community 37 - "._locked"
Cohesion: 0.11
Nodes (4): default_outbox_file_lock(), default_outbox_permissions(), OutboxFileLockPort, register_outbox_file_lock()

### Community 38 - "OutboxPermissionsPort"
Cohesion: 0.07
Nodes (35): default_outbox_dir_renamer(), register_outbox_dir_renamer(), has_committed_ack_page_files(), enqueue_fallback_gap(), _pending_gap_stamp(), _reserve_slot(), compute_projected_hook_recovery(), preflight_hook_cursor_size() (+27 more)

### Community 39 - "SkillRestoreStageHook"
Cohesion: 0.12
Nodes (15): Kỹ năng, kiểm duyệt và kích hoạt (`SP3-3`), 3. Danh mục Crashpoint thực thi SP3-2 / SP3-3 (đồng bộ `docs/design/sp1-crash-table.md`), SP3 Restore, Version Fence & Crash Matrix (Thiết kế SP3-0), C2 — Marking superseded heads `dormant` breaks pinned historical revisions, I4 — DR reconciliation (`reconcile_skill_blocks`) & restore (`SkillRestoreStageHook`) missing identity, epoch, resource-quarantine, and corrupt-live-DB handling, Re-Audit Important #1 — Stale `(11, 8)` / capability expectations & real restore/privacy regressions uncovered by full suite, C3 — `l1_ref` Quarantine Gaps Across Selection, Search, Delivery, Read, Pin & Restore, Critical Findings (+7 more)

### Community 40 - "InstalledEnv"
Cohesion: 0.03
Nodes (116): Task 2: Tối ưu từng file theo bảng mục tiêu, measure(), build_tool_caller(), test_prepare_task_discover_skips_idempotency_routes_readonly_and_enforces_checkout_match(), _assert_cli_error(), _assert_completed_doctor_json(), _assert_human_doctor_text(), _init_via_installed_wheel() (+108 more)

### Community 41 - "test_signer_and_layer2_authority.py"
Cohesion: 0.09
Nodes (35): Review Focus, _b64u(), _raw_http(), _redeem_cookie(), _SyntheticPasskey, test_review_web_cli_argv_and_python_i_dispatch(), test_review_web_loopback_host_origin_csrf_csp_xss_and_bounds(), test_review_web_passkey_ceremony_sign_count_and_case31_subject_refresh() (+27 more)

### Community 42 - "JobRecord"
Cohesion: 0.11
Nodes (8): cancel_batch(), InvocationRecord, JobRecord, _accounting_state(), _bounded(), _decoded(), _epoch(), JobKernelTxReads

### Community 43 - "run_gate"
Cohesion: 0.04
Nodes (59): SP2-5 · Adapter Claude Code & Codex, xác minh lớp 2 (`NativeHostReceipt`) và diễn tập M1, _aggregate_main(), _check_suite_attrs(), _ConfinedDir, _Evidence, EvidenceDirError, _GateIoStatusBlock, _GateIoStatusUnion (+51 more)

### Community 44 - "test_i4_vanished_entry_walk.py"
Cohesion: 0.08
Nodes (36): test_r7_control_static_access_denied_at_set_security_fails_closed(), _clean_tree(), _deny(), _DenyLstat, _matches(), _patch_get_security(), wrapper(), _patch_scandir() (+28 more)

### Community 45 - "FixtureKernelDomain"
Cohesion: 0.07
Nodes (36): SubmittedKernelRequest, KernelBridge, _count_rows(), _desc(), _expect_err(), _expect_ok(), FakeMonotonicClock, _open_fixture_runtime() (+28 more)

### Community 46 - "LineageRef"
Cohesion: 0.05
Nodes (43): resolve(), _commit_delivery(), commit_new_labeled_delivery(), _deadline(), aggregate_delivery_fields(), AggregatedField, append_field_lineage_by_digest(), append_task_bound() (+35 more)

### Community 47 - "test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent"
Cohesion: 0.14
Nodes (26): _CountingStore, _entries(), _expect(), _fail_retry(), _holds(), _invocation(), _job_row(), _lease() (+18 more)

### Community 48 - "test_kernel_native_receipt_contract.py"
Cohesion: 0.05
Nodes (63): 1. Quy tắc xin phép D8 trước khi chạm host thật, 2. Bảng Q4 · Tách biệt kết quả lịch sử T0 và verdict Task 9, 3. Quy trình chuẩn bị môi trường owner và preflight trước probe, 4. Các bước chạy kiểm chứng trên từng host được duyệt (D2 + D3), Checklist kiểm chứng kết nối native · SP1 đợt 2 (Task 9), Task 9 · Native connection và bàn giao đợt 2, D · T9 chuẩn bị fixture, native sau gate T8, _build_wheel_probe_and_obs() (+55 more)

### Community 49 - "SignerEnrollment"
Cohesion: 0.04
Nodes (74): C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths, 1. R10-01 · P2 (I10) — Anchor Legacy Markdown Recovery on Known `title` (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R11-01 · P2 (I10) — Evaluate All Candidates Before `expected_title` Anchoring in `extract_sections_strict` (`_kernel_skills.py`), 1. R12-01 · P2 (I10) — Fail-Closed Single-Boundary `## When to Use` Recovery Without Metadata Title Anchoring (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R13-01 · P2 (I10) — Reject Any Second Fence-Balanced Decomposition Across `w_candidates[1:]` (`_kernel_skills.py`, `test_sp3_skill_submission.py`), 1. R14-01 · P2 · I10 — `[1, 0, 1]` 3-Candidate Dual-Split Tests & `w_candidates[1:2]` Mutation Proof (`tests/integration/test_sp3_skill_submission.py`), 1. R15-01 · P2 — Full 5-Field `sections` Dictionary Assertions Across Positive & Partial-Patch Paths (`tests/integration/test_sp3_skill_submission.py`), 1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`) (+66 more)

### Community 50 - "open_cloned_runtime"
Cohesion: 0.04
Nodes (102): ApplyJournal và recovery_grant (SP1 đợt 3, I3-3), Backup, Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2), Capture Outbox và Ingest (`SP2-2`), Doctor `--fix` (SP1 đợt 4, I4-4), Handoff commit và C5 response flush (`SP2-4`), Migrate, Policy và kho (+94 more)

### Community 51 - "_privacy_rules.py"
Cohesion: 0.04
Nodes (37): _compile_policy(), _CompiledPolicy, _count_elements(), _entropy(), _entropy_weights(), _entropy_weights_table(), _exact_json_bytes(), _high_entropy() (+29 more)

### Community 52 - "DaemonDoctorRunner"
Cohesion: 0.04
Nodes (24): DoctorOperatorTicket, DaemonDoctorRunner, _due(), prepare_report(), rebind_after_restore(), wait_report(), _PendingSettle, _claim_and_launch_worker() (+16 more)

### Community 53 - "test_paths.py"
Cohesion: 0.15
Nodes (18): default_data_root(), OsPathSafety, _required(), test_default_data_root(), test_default_data_root_missing_variable(), test_inspection_failure_fails_closed(), lstat(), test_linked_ancestor_is_refused() (+10 more)

### Community 54 - "test_capture_envelope_and_privacy.py"
Cohesion: 0.08
Nodes (32): _base_event_dict(), _base_gap_dict(), _clean_hook_env(), _seed_outbox_frames(), _sized_event_dict(), _spawn_hook(), test_hook_entry_backlog_stays_within_budget_and_preserves_idempotency(), test_hook_entry_bounded_under_spool_lock_contention_and_refuses_gap_raw_session_leak() (+24 more)

### Community 55 - "test_gate_receipt.py"
Cohesion: 0.05
Nodes (68): Fix note · `SP2-958A683-P2` (Loại bỏ prefilter substring thô trước `ast.parse` ở các oracle kiểm tra AST), Task 17: Gate và receipt, build_receipt(), default_pytest_shards(), _estimated_file_cost_ms(), InterpreterInfo, parse_collected(), partition_files() (+60 more)

### Community 56 - "test_t8_review_p01_r3_spellings.py"
Cohesion: 0.07
Nodes (47): test_n01_n1_long_fixtures_are_on_the_right_side_of_the_reference(), _check(), _policy(), test_n01_r2_edge_token_has_the_exact_outcome(), test_n01_r2_edge_token_matches_the_reference_under_every_wrapper_combination(), test_n01_r2_fixture_agrees_with_the_reference(), test_n03_twin_fixtures_agree_with_the_reference(), _apply() (+39 more)

### Community 57 - "_run_main"
Cohesion: 0.21
Nodes (8): _run_main(), _fake_exit(), _gaps(), _StallingSpool, test_a_slow_diagnostic_log_cannot_spend_the_capture_gap_reserve(), test_stalled_outbox_write_leaves_a_durable_capture_gap_before_the_hook_ends(), test_the_hard_cap_counts_from_process_entry(), test_the_hard_cap_is_counted_from_the_hosts_spawn()

### Community 58 - "test_i4_r3_remediation.py"
Cohesion: 0.07
Nodes (35): _apply_dh_variant(), _assert_no_rotation_write(), _CountingSupervisor, _data(), _live_writer_epoch(), _logs_state(), _m1(), _snap() (+27 more)

### Community 59 - "review_profile.py"
Cohesion: 0.05
Nodes (78): R1 F1 (Containment-Required Pass Criterion & Pre-Assignment Suspended Launch), R2 F2 (Pre-`Popen` Non-`win32` Refusal & Platform-Scoped Tests), S2-11 Bounded I/O (`#172` Important: Non-Blocking Bounded Pipe Close & Pre-Thread Deadline Start), S2-12 Bounded I/O (`#181` Important: Post-Cutoff `TimeoutExpired` Enforcement & Safe Close-Thread Startup), S2-13 F5 (`#202` Important `Bounded I/O`: Strict `deadline` Cutoff Priority Across Overflow, Decode & Custom `communicate`), S2-1 F1 (Python 3.11 >64 KiB Stdin Pipe Deadlock via Handle-Pinned Temp File), S2-1 F2 (PID-Reuse Protection via `IsProcessInJob`, `_win32_inherited_parent_pid`, & `TerminateJobObject`-Only Termination), S2-1 F6 (Pre-Job Suspended Orphan Cleanup on Capture/Assign Faults) (+70 more)

### Community 60 - "test_t9_gate_job_drain.py"
Cohesion: 0.12
Nodes (16): _win32_close_job(), ApiCall, JobOs, test_already_gone_process_is_not_an_unknown_live_process(), test_empty_job_closes_without_process_waits(), test_handle_close_failure_still_attempts_all_owned_handles_then_refuses(), test_invalid_or_duplicate_process_identity_never_opens_a_handle(), test_job_close_observes_all_processes_beyond_one_win32_wait_group() (+8 more)

### Community 61 - "PrivacyFilter"
Cohesion: 0.07
Nodes (49): build_privacy_corpus_sample(), build_unclosed_private_tail_sample(), build_wire_privacy_sample(), _corpus(), _local_privacy(), PrivacyFilter, apply_skill_privacy_op(), FilterPolicy (+41 more)

### Community 62 - "test_ledger.py"
Cohesion: 0.08
Nodes (46): counter(), CounterProjection, append_n(), callers_of(), refers(), visit(), capture(), counter_in() (+38 more)

### Community 63 - "InstalledServeProcess"
Cohesion: 0.04
Nodes (25): test_t9_r05_win32_descendant_snapshot_pin_rejects_recycled_child_occupant(), test_t9_r05_win32_unpinned_ticks_never_terminates_or_waits_reopened_pid(), test_win32_descendant_pids_exited_root_open_handle_and_recycled_ppid_rejection(), _wrapped_prep(), __getattr__(), _stop_tree(), inc2_child_env(), InstalledServeProcess (+17 more)

### Community 64 - "HttpFramingError"
Cohesion: 0.12
Nodes (12): FramedReader, _has_forbidden_ctl(), HttpFramingError, _remaining_seconds(), ResponseHead, _validate_framed_headers(), _validate_header_line(), write_all() (+4 more)

### Community 65 - "OwnerLoop"
Cohesion: 0.06
Nodes (11): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal-P2 (P2): Oracle Cutoff Chung Cho Shutdown Daemon (`test_kernel_daemon.py:5223`), expire(), OwnerSession, _run_capture(), teardown_on_owner() (+3 more)

### Community 66 - "_observe_raw_file_io"
Cohesion: 0.06
Nodes (48): Class 2: Cross-Platform `sys.platform` Type Narrowing (`scripts/gate.py`, `test_gate_receipt.py`, `test_apply_backup_mode.py`), _all_pin_probes_blocked(), _dispatch_raw_io_audit(), _extract_nt_object_name(), _fd_final_path(), _is_confined_posix_leaf_open(), _observe_raw_file_io(), _audit_cb() (+40 more)

### Community 67 - "test_cas.py"
Cohesion: 0.07
Nodes (56): CAS, Ledger, Store, seed_store(), capture(), policy(), raising(), fn() (+48 more)

### Community 68 - "Connection"
Cohesion: 0.06
Nodes (27): Stage-2 R2 Minors A & B (`Fixed Here`), _policy_v10(), _policy_v11(), _policy_v2(), _policy_v3(), _policy_v5(), _policy_v6(), _policy_v7() (+19 more)

### Community 69 - "bootstrap_templates.py"
Cohesion: 0.10
Nodes (33): Task 2: `core` — lỗi, canonical digest, UUIDv7, crashpoint, check_clean_text(), digest_json_value(), invalid_config(), revision_conflict(), _argv_runs_hook(), _current_part(), _event_list() (+25 more)

### Community 70 - "SkillRevisionView"
Cohesion: 0.04
Nodes (25): Cập nhật tham chiếu SP2-5, Fix Note · Re-review SP3-0 Vòng 2 (R2-01..R2-05), R2-02 · P2 · Đọc lại revision còn tồn tại trong snapshot theo `revision_epoch` lúc commit, R2-03 · P2 · Oracle O5 chỉ dùng lesson `active` và tính ngân sách theo payload L0 thực tế, R2-04 · P1 · Phục hồi `skill_activate` kiểm quyền hiện hành và phân biệt đã commit, R2-05 · P2 · Pin trong fixture dùng `SkillRef` đầy đủ kèm ca khác epoch, Important #2 (I1/I2) — Unified Repo Policy Enforcement Across Online Activation and Recovery, Important #3 (`reject_skill_op`) — Durable Grant & Crash Recovery for Proposal Rejection (+17 more)

### Community 71 - "_skill_schema.py"
Cohesion: 0.06
Nodes (24): I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills, Behavioral Mutation Receipts (Bug-Proof Testing), Critical Findings, Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`), Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission, Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay, Important #9 (I11) — `context_budget_tokens` Enforcement on Replay Renders, Important Findings (+16 more)

### Community 72 - "test_kernel_receipts.py"
Cohesion: 0.03
Nodes (97): Task 8 · Fault injection và full gate, test_health_delivers_through_real_tls_after_connection_setup(), _artifact(), _binding(), _call_idempotent_with_uncertain_retry(), _canary_evidence(), CapturedMcpSession, _dead_letter() (+89 more)

### Community 73 - "handoff_service.py"
Cohesion: 0.05
Nodes (53): 1. Invariant, 1. Invariant, 2. Sibling Sweep, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — Header L1/L2 Must Carry Committed `agent_ref` and `observed_ref`, Finding 2 (P2) — L2 `revision_history` Must Include Causal Prior Revisions Within 256 KB Budget Across Restores (+45 more)

### Community 74 - "test_durable.py"
Cohesion: 0.09
Nodes (38): DurabilityTier, DurablePublisher, assert_io_error(), publisher_with(), raising(), staged(), test_detect_fs_never_raises_for_missing_path(), test_detect_fs_reports_this_machine() (+30 more)

### Community 75 - "_doctor_reader.py"
Cohesion: 0.02
Nodes (126): 1. Điểm vào, 2. Năm mặt kiểm, 3. Phạm vi và giới hạn, 4. Bằng chứng, Bàn giao I4 → SP2-5 · Năm mặt kiểm M1, 2. Đọc báo cáo, Mẫu output đã lọc (`brain doctor --config <ABS> --json`), host_platform() (+118 more)

### Community 76 - "kernel_job_service"
Cohesion: 0.02
Nodes (128): Hợp đồng dùng chung xuyên suốt `SP2-1`..`SP2-5`, ContinuityExecutorPort, ContinuityWorkerCoordinator, _parse_iso_utc(), PreparedContinuityCommit, _task_id_from_payload(), _conflict(), _invalid() (+120 more)

### Community 77 - "reopen_kernel_job_runtime"
Cohesion: 0.02
Nodes (180): B · T7a stdio độc lập, T7b nối daemon, compute_harness_config_digest(), read_daemon_config(), CaptureClient, LoopbackClient, LoopbackTarget, drain_outbox(), _merge_acks() (+172 more)

### Community 78 - "test_i4_r7_leased_payload_settlement.py"
Cohesion: 0.09
Nodes (32): JobState, matches_terminal_retry(), settlement_matches(), _break_payload(), _doctor_payload(), _durable(), _failing_blob_open(), _lease_and_resolve() (+24 more)

### Community 79 - "execute_prepared_review"
Cohesion: 0.06
Nodes (36): Dataset Summary (Exact Bytes & Runner Invocation Counts), Round-6 M3 (`Minor` — Lens 11: Align `excl-after-last-call` Matrix Row With `last_verified_model_call_seq=12`), Stage-2 F6 (`Important` — Lens 10: Unshadowed Retry Regression Tests), _assert_no_internal_metadata(), test_approved_new_recipient_filters_each_source_lineage(), test_discard_authority_and_lineage_acl_guards_unshadowed(), test_exclusion_matrix_and_positive_twin_capture_exact_bytes(), test_missing_target_profile_and_zero_eligible_fallback_contract() (+28 more)

### Community 80 - "execute"
Cohesion: 0.23
Nodes (8): _await_owner_future(), _check_live_budget(), execute(), _fix_on_owner(), _phase1(), _phase3(), _phase3_doctor(), slow()

### Community 81 - "LineageRef"
Cohesion: 0.10
Nodes (21): 2. Repo X / Repo Y 2-Skill Batch Dataset, I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub, D6. Privacy và lineage trước khi mở đường ghi, admit_client_sources(), lineage_field(), redact_lineaged_field(), union_lineage(), LineagedField (+13 more)

### Community 82 - "DeferredCallbackFuture"
Cohesion: 0.11
Nodes (15): collect_deferred_callbacks(), DeferredCallbackFuture, _invoke_user_cb(), is_collecting_deferred_callbacks(), _make_future_cbs_thunk(), _run(), noop_thunk(), safe_cancel() (+7 more)

### Community 83 - "permissions.py"
Cohesion: 0.08
Nodes (24): Task 4: Quyền owner-only và đồng hồ, _permission_guard(), _allowed_aces(), _ancestors(), _collect_problems(), _current_user_sid(), _decode_allowed_aces(), _inspect_error() (+16 more)

### Community 84 - "test_remediation_i2_t3_lineage.py"
Cohesion: 0.12
Nodes (43): binding_identity_digest(), binding_lineage_ref(), field_path_digest(), KernelWorkspaceStore, StoreSourceRestrictions, partial(), _artifact(), _assert_structural_uniqueness() (+35 more)

### Community 85 - "test_t9_client_sighting.py"
Cohesion: 0.08
Nodes (40): _closure_fn(), _conn_state(), hooks(), _make_fake_iphlpapi(), _make_fake_proc(), _next_tick(), _patch_libproc_cdll(), _safe_identity_hooks() (+32 more)

### Community 86 - "test_cas_gc.py"
Cohesion: 0.14
Nodes (21): GcReport, blob_file(), _Busy, gc_once_before_first_hold(), GcRace, hold(), store(), test_gc_between_put_of_aged_existing_blob_and_hold_never_leaves_dangling_ref() (+13 more)

### Community 87 - "schema.py"
Cohesion: 0.09
Nodes (45): _readable(), ensure_readable(), ensure_writable(), initialize(), _meta(), _policy_v1(), readmit_writable(), SchemaInfo (+37 more)

### Community 88 - "test_i2_close_01_wire_replay.py"
Cohesion: 0.14
Nodes (25): _admit_q(), _assert_replay_and_conflicts(), _assert_size_cap_rejected(), _call_at_bytes(), _ctx(), _envelope_at_bytes(), _expect_conflict(), _expect_ok() (+17 more)

### Community 89 - "test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises"
Cohesion: 0.06
Nodes (46): evaluate_cold_client_probe(), evaluate_privacy_probe(), evaluate_warm_prepare_probe(), main(), _measure(), nearest_rank_percentile(), perf_receipt_name(), _preserved() (+38 more)

### Community 90 - "BoundedJsonWorker"
Cohesion: 0.11
Nodes (4): BoundedJsonWorker, _terminate(), _Probe, _spawn()

### Community 91 - "Runtime"
Cohesion: 0.15
Nodes (48): Task 3 · Workspace identity, privacy và lineage, resolve_binding(), resolve_task_binding(), _live_layer2_degraded(), WorkspaceSelector, Runtime, StoreWorkspaceMirror, dan() (+40 more)

### Community 92 - "run_hook"
Cohesion: 0.07
Nodes (27): _hard_exit(), main(), _body(), _log(), _make_spool(), run_hook(), _write_static_log(), _setup() (+19 more)

### Community 93 - "parse_json"
Cohesion: 0.03
Nodes (70): 1. Phạm vi SP1 đợt 2 và phần chuyển giao, Không thuộc SP1 đợt 2 (hoãn đúng theo D1–D8 và spec §20), Đã hoàn thiện trong kernel SP1 đợt 2, Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện, Task 1 · Schema canonical, codec và catalog, AuthGate, evaluate_shallow_health(), tool_uses_idempotency() (+62 more)

### Community 94 - "normalize_call"
Cohesion: 0.14
Nodes (42): Task 4 · Dispatch, idempotency và deadline state machine, Thứ tự thực hiện 4a–4c, compute_request_hmac(), normalize_call(), _auth_for(), _count_rows(), _ctx_for(), _desc() (+34 more)

### Community 95 - "PolicySkillReviewMixin"
Cohesion: 0.12
Nodes (5): SkillReviewInvocationRecord, _decode_invocation(), PolicySkillReviewMixin, _require_utc_day(), _inv_select_cols()

### Community 96 - "_wire_handoff.py"
Cohesion: 0.08
Nodes (40): C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads, _encode_wire_str(), check_utf8_strict(), validate_resource_relpath(), check_wire_keys(), _require_dict(), require_nonempty_wire_text(), _require_unique_opaque_id_list() (+32 more)

### Community 97 - "KernelRecord"
Cohesion: 0.04
Nodes (40): _apply(), cancel(), read(), read(), lease(), prune(), retry(), start() (+32 more)

### Community 98 - "DataRoot"
Cohesion: 0.04
Nodes (67): 2. Ma trận Version Fence (`SP3-2` / `SP3-6`, Review Lens #3), Bảng đối chiếu 11 Lens (gồm cả bề mặt mới thêm của bản sửa), Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện, Review và xử lý kế hoạch SP1 đợt 3 (`I3-R1`..`I3-R12`) · 18/11/2026, 5. P2 (I9) — Historical Binary Entrypoint Alignment in Crash Matrix & Frozen-Binary Staging Guarantees (`sp3-restore-and-crash-matrix.md`, `test_sp3_skill_restore.py`), SP3-6 Codex Round 7 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 5. P3 (I9) — Align `sp3-restore-and-crash-matrix.md:49` with `sp1-crash-table.md:214` on `READY` Creation Timing (`sp3-restore-and-crash-matrix.md`), Task 14: Hoán đổi, phục hồi dưới lease, restore kho và restore policy (+59 more)

### Community 99 - "SkillRef"
Cohesion: 0.08
Nodes (66): 6. Variant Merge, Delivery Binding, Project-Content Sweep, and Parameterized §19 Thresholds, Stage-2 Round-11 Imp #1 (Lens 2, 4, 6: Verify live `repo_policies` owner in `record_usage` / `_verify_receipt_binding` & prune grants in `register_repo`), Stage-2 Round-4 F1 (Lens 4, 7, 10: Delivery-read verification required for usage attribution & dormancy refresh), RepoPolicy, _issue_challenge_nonce(), _record_delivery_usage(), _run_clean_content_through_gate(), _setup_default_group_with_evidence() (+58 more)

### Community 100 - "Inc2ChildProcess"
Cohesion: 0.11
Nodes (5): test_t9_r05_inc2_child_suspended_spawn_and_early_launcher_exit_cleanup(), ChildOutcome, Inc2ChildProcess, test_posix_cleanup_cannot_signal_unowned_inner_process(), test_posix_cleanup_verifies_its_direct_child()

### Community 101 - "test_remediation_c01_r4_reading_leftovers.py"
Cohesion: 0.07
Nodes (37): a_link_named_like_a_leftover_is_not_followed(), assert_normal_data_intact(), database(), kill_a_reader(), leftovers(), seeded_root(), test_a_junction_named_like_a_reader_leftover_is_not_followed(), test_a_killed_readers_private_copy_is_removed_at_the_next_start() (+29 more)

### Community 102 - "crash_cases.py"
Cohesion: 0.03
Nodes (141): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal2-P2b (P2): Tách Hai Nhánh Envelope Uncertain Theo Đặc Tả §6.5 (`crash_cases.py`, `sp1-crash-table.md`), test_doctor_fix_positive_control_and_omission_detection(), _context(), test_attempt_three_dead_letters_after_claim_crash(), test_crash_before_commit_leaves_no_effect_and_one_retry_applies() (+133 more)

### Community 103 - "test_kernel_privacy.py"
Cohesion: 0.08
Nodes (47): project_manual_submission(), _apply(), _assert_no_canary(), _assert_safe_error(), _StepClock, test_acronym_and_digit_word_boundaries_split_sensitive_keys(), test_adversarial_inputs_stay_within_local_budget(), test_aws_access_key_id_is_redacted() (+39 more)

### Community 104 - "test_t8_closure_privacy.py"
Cohesion: 0.09
Nodes (40): _boundary_us(), _check_near_misses(), _check_patterns_redacted(), _components(), _concrete_component(), _corpus(), _entropy_failures(), _filtered() (+32 more)

### Community 105 - "test_cli_review_continue_and_operator_proposal_continue"
Cohesion: 0.14
Nodes (15): NoReplacePublisher, PinnedFilePermissionGuard, _create_md_proposal(), Ctx, _now_utc_fn(), _open_ctx(), _run_reconcile(), _seed_partial_apply() (+7 more)

### Community 106 - "reopen_kernel_job_runtime"
Cohesion: 0.01
Nodes (268): merge_json_keys(), SharedConfigMergerAdapter, reconcile_and_classify_journals(), RecoveryReport, TargetWriteInput, RiskResource, ManagedFormat, ProposalTarget (+260 more)

### Community 107 - "1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`)"
Cohesion: 0.25
Nodes (7): 2. R17-02 · P3 — Separate Revert Receipts Cleanly from Post-Revert Pytest Citations Across R14/R15/R16/R17 Fix Notes, 3.1 Provenance & Mutation FAIL Run (`mutants_r18.log:1-98`), 3.2 Logged Revert & Status Verification (`mutants_r18.log:100-109`), 3.3 Post-Revert Pytest GREEN Run (`mutants_r18.log:111-122`), 3. Isolated `Mutant R17-01` Full-Provenance Receipt (`mutants_r18.log`), 4. Final GREEN & Static Checks (strictly after final code/test edit & restoration), SP3-6 Codex Round 17 Remediation — 3-Part Fix Notes & Full-Provenance Mutation Receipt

### Community 108 - "test_gate_time_budget.py"
Cohesion: 0.13
Nodes (16): clean_environment(), _cli(), _drive(), _Reached, _slow_steps(), test_cli_default_budget_is_300(), test_cli_refuses_invalid_budget_before_any_work(), test_cli_time_budget_is_passed_to_run_gate() (+8 more)

### Community 109 - "_policy_skill_review_restore.py"
Cohesion: 0.13
Nodes (18): 6. Stage-2 Codex Review R3 `#333` 3-Part Fix Notes (`#1`–`#5` + Minors), Stage-2 `#3` [Important] — Scope-Isolated Policy Restore, Live-Cost Precedence & Snapshot-Only Divergence Lock, Stage-2 R2 `#3` [Important] — Policy Restore Identity Fidelity Without Synthetic Attempts/IDs, Stage-2 R3 `#1` [Critical] — Durable Pending-Rollover Recovery Across Crash Between `policy.db` and `store.db`, Stage-2 R3 `#3` [Important] — Require Durable `invocation_id` Agreement for Policy Restore In-Place Merge, Stage-2 R3 `#4` [Important] — Canonical Conflict Deduplication Across Repeated & Cross-Table Restores, SkillReviewQuotaStatus, _query_quota_status_conn() (+10 more)

### Community 110 - "Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan"
Cohesion: 0.05
Nodes (36): 2. Kết Quả Cân Chỉnh Task 5 (`scripts/gate.py` `_HEAVY_FILE_COST_MS`), 4. Kết Quả Gate Đã Đo Trên `5ee4f35` Và Bước Nghiệm Thu Sau Vá W3, Báo Cáo Khắc Phục Kiểm Tra Độc Lập & Đo Lường Thực Tế (`remediate-runtime-opt`), Bước tiếp theo ngay sau commit vá AST prefilter:, Kết quả 4 lượt gate trên commit sạch `4f5138c` (`final-remediate-gate-v7`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `5ee4f35` (`final-remediate-gate-v6`, cache wheel lạnh, `--shards 6`):, Kết quả 4 lượt gate trên commit sạch `b289f87` (`final-remediate-gate-v8`, cache wheel lạnh, `--shards 6`):, Kết quả gate `final-remediate-gate-v10` trên `f5eab59` (`--shards 6`, cache wheel lạnh): (+28 more)

### Community 111 - "LoopbackServer"
Cohesion: 0.08
Nodes (12): 1. Invariant, 3. Lens table, Finding Reseal2-P2a (P2): Vòng Đời Kết Nối Trong Ca Đối Chứng Lookup PID (`test_kernel_native_receipt_contract.py`), _abandon_reply_future(), _accept_loop(), _conn_worker(), _handle_capture_batch(), _reject_non_mcp_tool_token() (+4 more)

### Community 112 - "test_remediation_c08_gate_environment.py"
Cohesion: 0.09
Nodes (31): acceptance_paths(), assess_environment(), collect_environment(), assess(), EnvironmentFacts, RootFacts, facts(), FakeProbe (+23 more)

### Community 113 - "test_t9_libproc_client_pid.py"
Cohesion: 0.12
Nodes (20): _client(), _fake_proc(), _FakeLibproc, _fdinfo(), _lookup(), _lsof(), _on(), _patch_libproc_cdll() (+12 more)

### Community 114 - "test_doctor_cli.py"
Cohesion: 0.04
Nodes (26): Bảo đảm của chính ma trận, 3. Đối Chiếu T01–T50 và Bảng Nghiệm Thu A1–A7 (Số Liệu Thật `claude-r11-diag` -> `diag-remediate-v11`), Bảng Tiêu Chí A1–A7 Cho Các File Đã Sửa Trên `remediate-runtime-opt`, _capture_event_row(), _error_code(), test_brain_init_routes_to_the_isolated_init_entry(), test_main_with_explicit_argv_never_replaces_the_calling_process(), test_operator_endpoints_refuse_harness_bearers_and_admit_user_cli() (+18 more)

### Community 115 - "_ArbiterTestSession"
Cohesion: 0.07
Nodes (3): _ArbiterTestSession, _factory_b(), test_owner_loop_arbiter_wait_uses_shared_cutoff_and_rechecks_after_wake()

### Community 116 - "test_remediation_c08_r6_root_itself.py"
Cohesion: 0.15
Nodes (23): test_a_trusted_shared_root_below_a_linked_ancestor_remains_accepted(), test_an_absent_root_below_a_regular_file_is_not_accepted(), test_an_ordinary_vietnamese_space_path_remains_accepted(), test_forbidden_windows_raw_syntax_is_not_admitted(), environment_of(), grant(), path_entry(), reasons_naming() (+15 more)

### Community 117 - "test_t8_review_w01_canonical_reuse.py"
Cohesion: 0.07
Nodes (25): compute_canonical_payload_hmac(), compute_idempotency_key_hash(), DedicatedOwnerHarness, test_commit_continues_after_unknown_response(), _hook(), test_deadline_racing_enter_commit_has_one_response(), test_duplicate_responds_while_owner_commit_is_blocked(), test_prequeue_auth_and_hmac_do_not_call_policy_store_while_owner_is_blocked() (+17 more)

### Community 118 - "_drive"
Cohesion: 0.16
Nodes (9): _assert_no_ok_sample_with_foreign_span(), _Clock, _drive(), _foreign(), _Harness, _run_on(), test_r5_failed_response_never_yields_an_ok_sample_under_overlap(), test_r5_no_ok_sample_carries_a_span_of_another_request() (+1 more)

### Community 119 - "test_reducers_reject_fenced_mismatches_on_retry_terminal_and_settled_without_mutating_rows"
Cohesion: 0.10
Nodes (18): _apply_provider_settled(), _corrupt(), _int(), _meta(), _one_row(), _opt_int(), _opt_text(), ProviderInvocationProjection (+10 more)

### Community 120 - "FixturePromotionStore"
Cohesion: 0.06
Nodes (32): 1. Explicit Scope Notice (`fixture` vs `native`), Stage-2 Round-10 F1-adj (Lens 6, 7: Scope replay reservation key to authenticated `(owner_id, repo_id, principal_id, event_id)`), Stage-2 Round-10 F1 (Lens 4, 6: Deduplicate authenticated `record_usage` calls across all channels `mcp_delivery`, `mcp_explicit`, `local_file`), Stage-2 Round-10 F2-adj (Lens 6, 7, 8: Verify evidence `(owner_id, repo_id, kind, digest)` identity pinning inside `_has_restricted_lineage`), Stage-2 Round-10 F5 (Lens 7, 10, 11: Enforce strict per-node JUnit XML failure parity with zero cross-node pooling), Stage-2 Round-10 Fix Notes (`@codex-reviewer` `#126`: F1, F1-adj, F2-adj, F4, F5, M1–M2), Stage-2 Round-10 M1 (Lens 10: Make `PROJECT` altered-retry test reach `event_id` dedup and add positive fresh-`event_id` control), Stage-2 Round-10 M2 (Lens 10, 11: Align mutation summary counts in §7 to current suite & remove stale `deselected` counts) (+24 more)

### Community 121 - "re"
Cohesion: 0.08
Nodes (12): ci_jobs(), ci_steps(), _job_git_environment(), test_ci_checkout_steps_require_full_history_fetch_depth_zero(), test_ci_forbids_pwsh_and_mandates_bash_for_test_execution_steps(), test_ci_initial_and_gate_checkouts_use_reviewed_bytes_with_hostile_git_defaults(), test_ci_checks_externally_anchored_seal_before_and_after_acceptance(), test_ci_seal_helper_rejects_changed_input_and_changed_manifest() (+4 more)

### Community 122 - "test_t8_closure_normalize.py"
Cohesion: 0.12
Nodes (22): Task 7 · CLI và MCP stdio shim, select_workspace(), SelectedWorkspace, WorkspaceProfile, _clone_json(), normalize_shim_args(), _make_secure_dir(), _sample_profile() (+14 more)

### Community 123 - "test_win32_job_object_lifecycle_and_non_win32_graceful_noop"
Cohesion: 0.05
Nodes (25): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W3 & Rereview P2 (P2): Oracle Kill Tiến Trình, Job Object & Process Group (`test_gate_receipt.py`), _clean_env(), _kill_tree(), _ProcessCleanupError, run() (+17 more)

### Community 124 - "test_kernel_job_worker.py"
Cohesion: 0.11
Nodes (20): WorkerUsage, clock(), _ClosedPolicy, _command(), executor_factory(), _expect(), _item(), Mono (+12 more)

### Community 125 - "PolicyView"
Cohesion: 0.05
Nodes (15): Task 10: GC của CAS, Task 9: CAS có holder, Global Constraints, D4. Side effect và replay, RetentionClass, PolicyView, _meta_text(), _StaticRoPolicyView (+7 more)

### Community 126 - "test_outbox_durability_and_limits.py"
Cohesion: 0.06
Nodes (28): _clean_env(), _mk_event(), _mk_gap(), test_ack_is_durable_and_unknown_sequences_are_safe(), test_enqueue_and_read_pending_are_detached_from_caller_mutation(), test_enqueue_rejects_non_record_objects(), test_enqueue_survives_immediate_os_exit_after_commit(), test_outbox_100mb_default_smaller_cap_enospc_and_space_reclaim() (+20 more)

### Community 127 - "PermissionGuard"
Cohesion: 0.15
Nodes (24): PermissionGuard, guard(), secured_file(), test_ancestor_with_only_add_file_for_users_is_accepted(), test_ancestor_with_takeover_right_for_users_is_reported(), test_everyone_ace_is_reported(), test_fake_clock_advances_and_sets(), test_fake_clock_refuses_naive_datetimes() (+16 more)

### Community 128 - "daemon_entry.py"
Cohesion: 0.03
Nodes (50): verify_server_tls_files(), OperatorHandle, sweep_legacy_continuity_copies(), outcome_to_json(), register_maintenance_backend(), _check_tls_utc_window(), _open_owner_session(), serve() (+42 more)

### Community 129 - "utc_timestamp"
Cohesion: 0.04
Nodes (83): Finding B — Architecture Layer Boundaries (`ports` / `storage` vs `domain`), 1. Invariant, 2. Sibling Sweep, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `prepare_task` Degraded Codes for `discover` and `work`, SP2-4 Review Fix Note (`9c4c738` -> Remediation Round 3), 2. Sibling Sweep, 1. Invariant (+75 more)

### Community 130 - "inc3_i34_crash_cases.py"
Cohesion: 0.17
Nodes (10): active_held_digests(), _inspect_after_ev1(), _verify_enforced(), test_installed_i34_wheel_crash_recovery_after_swap_before_effect_drain(), I34CrashCase, I34Seed, _I34Template, prepare_i34_seed() (+2 more)

### Community 131 - "test_operator_doctor_report_state_change_between_phase1_and_phase3"
Cohesion: 0.08
Nodes (22): _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _init_store_with_tls(), _ReadOnlyPublisherProxy, _restore_msg(), _ro_db(), _run_online_restore() (+14 more)

### Community 132 - "storage/test_remediation_i2_os01.py"
Cohesion: 0.10
Nodes (22): _assert_traced_durability_pragmas(), _build_uncheckpointed_wal_root(), _find_snapshot_connection(), _install_sqlite_tracer(), tracing_connect(), _make_probe_apply(), _make_traits(), _open_connections_by_path() (+14 more)

### Community 133 - "ArtifactSendAttempt"
Cohesion: 0.05
Nodes (14): SP2-1 · Hợp đồng `mcp-tools-v2`, handshake `schema_digest` và kênh wire nội bộ, ArtifactReadAck, ArtifactSendAttempt, SendAttemptCompletion, SendAttemptState, _has_extended_columns(), insert_read_ack_row(), insert_send_attempt_row() (+6 more)

### Community 134 - "ApprovalMessage"
Cohesion: 0.02
Nodes (121): Global Constraints, I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash, I3-1 · Signer, cổng duyệt ba lớp và khởi tạo kho (`brain init`), I3-3 · Hướng phục hồi (`direction`), `recovery_grant` và ma trận điểm crash từ wheel, I3-5 · Trang duyệt `review_web`, cài rule §7.4 và bàn giao sang Đợt 4 / SP2, Quy trình nghiệm thu mỗi task, SP1 đợt 3 · Bootstrap, review/apply và restore — Implementation Plan, Điểm chốt trước triển khai (+113 more)

### Community 135 - "PolicyAccountingMixin"
Cohesion: 0.14
Nodes (10): AccountingInvocationRecord, AccountingLockRecord, canonical_decimal(), _committed_sum(), _decode_inv(), _decode_lock(), _is_month_period(), _month_key() (+2 more)

### Community 136 - "worker_rules.py"
Cohesion: 0.11
Nodes (12): execute_continuity_refresh_payload(), _extract_command_text(), _extract_edited_file_paths(), extract_observed_summary(), _invalid(), _parse_iso_utc(), _require_aware_utc(), should_schedule_refresh() (+4 more)

### Community 137 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.09
Nodes (25): _both_paths(), _expand_class(), _filtered(), _fixed_token_failures(), fixed_token_samples(), _key_value_cases(), key_value_names(), test_r2_added_fixed_token_shape_is_redacted() (+17 more)

### Community 138 - "_log_rotate.py"
Cohesion: 0.13
Nodes (20): 1. Chế độ chạy, 3. Thao tác sửa an toàn, 4. Chạy nền, 5. Xử lý sự cố, 6. Bằng chứng nghiệm thu, Runbook · `brain doctor`, _finish_shifting(), _is_link_stat() (+12 more)

### Community 139 - "FsInfo"
Cohesion: 0.15
Nodes (20): Task 5: `durable_publish` và mức độ bền, _components(), DarwinPublisher, _detect_darwin(), detect_fs(), _detect_linux(), _detect_windows(), _existing_ancestor() (+12 more)

### Community 140 - "inc2_native_owner.py"
Cohesion: 0.04
Nodes (64): test_t9_r07_collector_submit_and_finalizer_start_failures_preserve_worker_and_cleanup(), _utc_now_z(), readlink(), holder(), test_lsof_output_with_one_holder_on_two_fds_names_it(), test_lsof_output_with_two_holders_is_ambiguous(), test_proc_net_tcp_ip_matching_and_stripped_env_hygiene(), _bad_lookup() (+56 more)

### Community 141 - "test_t8_review_w01_private_equivalence.py"
Cohesion: 0.11
Nodes (27): _blank(), _corpus(), _filtered(), _marker(), _new_phase(), _old(), _old_private(), _OldReject (+19 more)

### Community 142 - ".reconcile_skill_blocks"
Cohesion: 0.12
Nodes (19): 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit, 9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment, Isolated Behavioral Mutation Receipts (4 Mutants Killed & Restored), Observed Check & Test Receipts, SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts, Verification & Behavioral Mutation Receipts (Bug-Proof Testing), 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof, 4. P2 (C1) — Bounded Integer Parsing for `main.meta.schema_version` (`> 18` Digits / `ValueError`) (+11 more)

### Community 143 - "test_remediation_i2_t4a.py"
Cohesion: 0.13
Nodes (27): _auth_for(), _build_r02_plan(), _clone_closed_data_root(), _ctx_for(), _desc(), _expect_err(), _expect_ok(), FakeObserver (+19 more)

### Community 144 - "_skill_ops.py"
Cohesion: 0.06
Nodes (37): I7 — Unguarded `SkillStore._read_conn()` inside active `KernelTx` write transactions, Re-Audit Minor #1 — Pending `OWNER -> PROJECT` parent head validation & uniform `variant_of` conflict handling, I3 — Missing Transactional CAS Closure Verification Before Head Flip, SkillScope, SkillSource, SkillStatus, compute_snapshot_skill_coverage_digest(), db_of() (+29 more)

### Community 145 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.13
Nodes (27): test_p01_r2_glob_edge_near_miss_stays_with_a_blocked_twin(), test_p01_r2_glob_edge_pattern_is_enforced_next_to_the_shipped_defaults(), test_p01_r2_glob_edge_pattern_is_enforced_under_every_wrapper_combination(), test_p01_r2_glob_edge_token_is_redacted_and_keeps_the_other_wrappers(), test_p01_r2_glob_edges_need_a_kept_wrapper_character(), _apply(), _check(), _components() (+19 more)

### Community 146 - "submit_episode"
Cohesion: 0.02
Nodes (127): 1.1 Bản đặc tả đã tham chiếu, 1.2 Ghim các nhánh & SHA tham chiếu, 1.4 Đầu mối phối hợp file dùng chung (sau khi ghim baseline SP2), 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6), 2.1 Định nghĩa vận hành trước khi đo, 2.2 Ba thí nghiệm O11 (trạng thái thực thi: `not_run`), 2. Giao thức thực nghiệm O11 và trạng thái hiện tại (SP3-0 mục 1–4), 3.1 Giới hạn kích thước UTF-8 và cấu trúc skill (`proposed_pending_review`) (+119 more)

### Community 147 - "test_t9_checkout_spelling.py"
Cohesion: 0.12
Nodes (13): _FakeFs, __init__(), inode(), _fold(), _install(), _Node, _spelling(), test_a_symlink_entry_is_never_chosen() (+5 more)

### Community 148 - "_safe_hooks"
Cohesion: 0.09
Nodes (19): _arm_premove_io_error(), _probe_fail_premove(), test_unrelated_process_creation_reads_cannot_cost_the_live_fd_sighting(), advance_close_on_unrelated_stat(), open_file(), read_text(), _closure_fn(), _conn_state() (+11 more)

### Community 150 - "_policy_skills.py"
Cohesion: 0.12
Nodes (22): Important #4 (I6) — Deterministic Ordering on Restore Pin/Loss No-Op Comparison, apply_reconcile_skill_blocks_in_tx(), PolicySkillMixin, apply_policy_v10(), apply_policy_v9(), carry_forward_skill_policy_from_live(), check_dr_lock_rows(), _decode_activation_grant() (+14 more)

### Community 151 - "_handoff_schema.py"
Cohesion: 0.09
Nodes (21): 11-Lens Table (Whole SP2-4 Change), Defect Classes Caught & Fixed During Integration and Audit, Evidence Receipts (Outside Repo Tree), Finding A — Task Scope Resolution on C5 ReadAck (`record_projected_read_acks`), Finding C — Fail-Closed Store v8 Upgrade Guard (`apply_handoff_store_v8`), Request for Independent Reviewer, SP2-4 Pre-Review Note (11-Lens Self-Audit), 1. Invariant (+13 more)

### Community 152 - "SkillReviewService"
Cohesion: 0.09
Nodes (10): 1. Architecture Summary (`SP4-1`), 2. Stage-1 Review `#308` 3-Part Fix Notes (`#1`–`#7`), 4. Stage-1 Round-3 `#322` 3-Part Fix Note (`Finding 1`), Finding `#1` [Critical] — Pre-Commit Quota Reservation, W1 Slot Preservation, MCP Idempotency Safety & Retry `ProviderInvocation` Ordering, Finding `#4` [Important] — Fenced Terminal Window Transitions, Atomic In-Tx Marker Guard & `ProviderInvocation` Parity, Finding `#5` [Important] — Principal Ownership, Credential Revocation & Scope ACL Enforcement Across All Entrypoints, SP4-1 Unified Skill Review Admission, Shared Store v14 / Policy v11 Foundation & Stage-1 Fix Notes (`2026-12-07`), Stage-2 `#7` [Important] — Automatic W1 Signal Gate, Transactional W2 Slot Fence, Active-Reuse Binding Parity, Same-Window Terminal Retry & Commit-Time §8.10:899 Preconditions (+2 more)

### Community 153 - "review_input.py"
Cohesion: 0.06
Nodes (40): 12. Stage-2 Round-6 Codex Finding Remediation Notes (3-Part Fix Notes for `#72`), 13. Stage-2 Round-7 Codex Finding Remediation Notes (3-Part Fix Notes for `#77`), 1. Owned Deliverables, 2. Outbound Canonical Projection, Window Digest Contract & Internal-Only Metadata, Round-4 F2 (`Important` — Lens 8: Per-`LineageRef` `owner_id`/`repo_id` & Item Binding Tokens), Round-5 F2 (`Important` — Lens 5, 6 & 8: Immutable Pre-ACL Content Snapshot & Alias Detachment), Round-5 M1 (`Minor` — Lens 6 & 7: Strict `ExposureEvidence` Typing in `ReviewCandidateItem` & `_evaluate_candidate`), Round-6 F1 (`Important` — Lens 6 & 8: Require `source_ref.kind == "event"` Across All `event_refs`, `source_refs`, & `material_refs` Paths) (+32 more)

### Community 154 - "test_remediation_c08_r2_real_probe.py"
Cohesion: 0.13
Nodes (16): assert_ancestor_problem_is_a_reason(), fake_token_api(), windll(), FakeAdvapi32, _Function, independent_app_container_query(), insecure_parent(), problems() (+8 more)

### Community 155 - "test_owner_driver_non_release_error_quiesced_and_timeout_logging"
Cohesion: 0.06
Nodes (22): 2. Sibling sweep, Finding SP2-V10-01 (P1): Khôi phục oracle near-deadline `100 ms` & kiểm PID thiếu/mất (`test_kernel_native_receipt_contract.py:5683`), _hold_lookup_before_reply(), _event_for(), _held_best_effort(), _held_release(), _tracked_lookup(), _wait_for_sock_lookup() (+14 more)

### Community 156 - "recheck_before_send"
Cohesion: 0.08
Nodes (39): 10. Stage-2 Round-4 Codex Finding Remediation Notes (3-Part Fix Notes for `#41`), 11. Stage-2 Round-5 Codex Finding Remediation Notes (3-Part Fix Notes for `#52`), 14. Stage-2 Round-8 Codex Finding Remediation Notes (3-Part Fix Notes for `#83`), 15. Stage-2 Round-9 Codex Finding Remediation Notes (3-Part Fix Notes for `#89`), 16. Stage-2 Round-10 Codex Finding Remediation Notes (3-Part Fix Notes for `#108`), 4. Pre-Send / Retry Recheck & Fallback Matrix (`test_runner_drift_before_send_does_not_spawn` & F1/F2 Tests), 5. Verification & Mutation Receipts (After Final Edit), Round-10 F1 (`Important` — Lens 4, 7 & 9: Distinct `policy_read_failed` + Static `diagnostic_code` on Post-Run Fallback Read Errors) (+31 more)

### Community 157 - "test_t8_review_r01_path_enforcement.py"
Cohesion: 0.15
Nodes (3): _Glob, _glob_units(), _unit_regex()

### Community 158 - "test_i4_r8_doctor_integrity_settle.py"
Cohesion: 0.17
Nodes (17): _blocked_report(), _run(), _break_blob(), _durable(), _err_code(), _poke_until(), _runs_for(), _seed_doctor_job() (+9 more)

### Community 160 - "test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race"
Cohesion: 0.10
Nodes (20): _verified_ssh_scratch_dir(), _ensure_scratch_base(), _adapters_with_scratch_base(), _adapters_with_secure_hook(), _grant_inheritable_admin_ace(), _make_wide_dir(), _SecureDirHookPermissions, test_r7_ensure_scratch_base_concurrent_barrier_race() (+12 more)

### Community 161 - "test_i3_1_review_regressions.py"
Cohesion: 0.15
Nodes (24): _arm_run_owner_spy(), _count_nonces(), _enroll_body(), _envelope(), _error_code(), _hold_owner(), _init_fixture(), _msg_from_challenge() (+16 more)

### Community 162 - "seed_principal_and_credential"
Cohesion: 0.03
Nodes (105): 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle, 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle, run_fixture_rehearsal(), _write_bootstrap(), create_store_tls(), build_default_handoff_domain(), CaptureProducerBinding, compute_session_ref() (+97 more)

### Community 163 - "init_store"
Cohesion: 0.03
Nodes (76): _complete_init_under_runtime(), drop_stages(), persist(), sweep_prefix(), track_stage(), _enroll_or_verify_signer(), _enrollment(), init_store() (+68 more)

### Community 165 - "test_i2_close_01_canonical_compat.py"
Cohesion: 0.14
Nodes (19): _assert_backup_rejected(), _assert_manifest_raw_u007f(), _Choice, _DictSub, _FloatSub, _ListSub, _pre_r41_json(), _rewrite_manifest_pre_r41() (+11 more)

### Community 166 - "_posix_dev_ino_sim"
Cohesion: 0.05
Nodes (40): _clone_stat_with_dev_ino(), _is_within_exact_components(), _posix_dev_ino_sim(), _alloc_fd(), close(), __init__(), _lex_norm(), _sim_close() (+32 more)

### Community 167 - "WorkspaceBinding"
Cohesion: 0.06
Nodes (24): Kiểm tra lại bản sửa, Kết luận đối chiếu, Quy trình release, Từng finding và cách xử lý, Đối chiếu review ngoài · SP1 đợt 2, Kết quả kiểm tra lại và provenance, Scope và gate, Xử lý từng nhận xét (+16 more)

### Community 168 - "StoreKernelTx"
Cohesion: 0.07
Nodes (12): admit_source_snapshot(), _not_found(), MirrorCandidate, SourceSnapshot, _decoded(), _lineage_ref(), _mirror_candidate(), _reading() (+4 more)

### Community 169 - "test_bounded_worker.py"
Cohesion: 0.14
Nodes (15): _bounded(), _bounded_failure(), spawn(), test_answer_before_reading_the_whole_request_fails_closed(), test_both_historical_workers_use_the_bounded_harness(), test_close_of_worker_ignoring_eof_is_bounded_and_kills_it(), test_close_reports_nonzero_exit_with_diagnostics(), test_hung_worker_times_out_with_diagnostics_and_is_gone() (+7 more)

### Community 170 - "process_started_at_for_pid"
Cohesion: 0.06
Nodes (28): test_utc_now_z_aligned_with_process_creation_clock_and_sub_millisecond_progression(), _holders_on_third(), test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline(), _gated_lookup(), _lookup_future_for_tid(), _orig_worker(), _recording_write_json(), _slow_120ms() (+20 more)

### Community 171 - "create_bootstrap_proposal"
Cohesion: 0.07
Nodes (13): create_bootstrap_proposal(), _validate_abs_path(), PolicyHarnessProfileValidator, _make_dir_link(), _seed_diagnostic_root(), test_bootstrap_service_and_cli_create_high_risk_proposal_without_writing_checkout(), test_doctor_strictly_readonly_and_surfaces_handover_states_drift_and_locks(), _write_test_profile() (+5 more)

### Community 172 - "SshSigVerifier"
Cohesion: 0.05
Nodes (35): Class 5: Strict Test Typing, Verifier Contract & List Item Oracle (`tests/integration/test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`), _invalid(), _Reader, _sk_flags(), SshSigVerifier, _unauthenticated(), _invalid(), _unauthenticated() (+27 more)

### Community 173 - "collect"
Cohesion: 0.12
Nodes (4): collect(), EnvironmentProbe, OsEnvironmentProbe, PathFacts

### Community 174 - "test_outbox_r8_migration_and_limits.py"
Cohesion: 0.11
Nodes (22): 1. Fix Notes Đầy Đủ Theo 11 Thấu Kính (`skills/review-lens/SKILL.md`), 1. Invariant, 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding SP2-1D20C1C-P2 (P2): Bỏ Qua Kiểm Tra Quyền Thư Mục Đích Xuất Hiện Sau `_scan_outbox` (`outbox.py:428-436`), Finding SP2-V10-01 & SP2-V10-02 & SP2-V10-03 (Khép Biên Bản Thẩm Định v10 `f5eab59`), Finding V4 & W1 (P1): `hook_entry.py` Atomic Append & Bug-Proof Testing (+14 more)

### Community 175 - "stdio.py"
Cohesion: 0.04
Nodes (61): encode_jsonrpc_result(), build_jsonrpc_result(), encode_jsonrpc_error(), JsonRpcError, JsonRpcId, parse_jsonrpc_frame(), validate_jsonrpc_id(), make_mcp_tool_result() (+53 more)

### Community 176 - "migrate_database"
Cohesion: 0.04
Nodes (51): 1. Bảng kiểm 11 Lens (`skills/review-lens/SKILL.md`), 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1, 3. Yêu cầu dành cho Reviewer độc lập, SP3-0 Pre-Review Note (11-Lens Check), TargetMigrationOutcome, PlatformTraits, copy_blobs(), copy_database() (+43 more)

### Community 177 - "acquire_writer"
Cohesion: 0.08
Nodes (37): Writer lock, Các điểm plan đã đúng, đối chiếu với code, LockFactory, LockHandle, acquire_writer(), LockState, fresh_root(), _PortOnlyLockFactory (+29 more)

### Community 178 - "Kế hoạch trích xuất Super-brain2"
Cohesion: 0.14
Nodes (13): 1. Nguồn và mục tiêu, 2. Vì sao không copy nguyên được (số đo trên `f83271d`), 3. Kiến trúc đích, 4. Hàng rào tự động (Giai đoạn 0, làm trước khi chuyển code), 5. Phạm vi và thứ tự chuyển, 6. Quy trình chuyển một module, 7. Quyết định cần chủ dự án chốt, 8. Rủi ro (+5 more)

### Community 179 - "init_store"
Cohesion: 0.11
Nodes (16): _f3_request(), _fail_marker_write(), _reserve(), test_f3_completed_and_user_owned_stores_refuse_init_without_mutation(), test_f3_foreign_byte1_stage_file_never_deleted_by_other_init(), test_f3_foreign_marker_and_stage_siblings_refused_without_mutation(), test_f3_foreign_path_injected_into_durable_staging_files_fails_closed(), test_f3_init_store_durable_recovery_across_tls_daemon_and_credential_failures() (+8 more)

### Community 180 - ".value"
Cohesion: 0.12
Nodes (3): _sensitive_key(), _Run, _TextScans

### Community 181 - "IdGenerator"
Cohesion: 0.38
Nodes (7): id_timestamp_ms(), IdGenerator, test_clock_rollback_keeps_ids_increasing(), test_counter_overflow_borrows_a_millisecond(), test_id_timestamp_ms_reads_the_embedded_timestamp(), test_ids_are_v7_and_strictly_increasing_across_4096_in_one_ms(), test_ids_from_threads_are_unique()

### Community 182 - "test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals"
Cohesion: 0.13
Nodes (16): _armor(), _b64u(), _challenge_from(), _count_immediate_writes(), _message_from_challenge(), _Passkey, _passkey_approval(), _s() (+8 more)

### Community 183 - "Intent"
Cohesion: 0.16
Nodes (25): held_digests(), validate_policy_intent_payload(), is_uuid(), build_policy_snapshot(), decode_stored_principal(), ensure_v2_tables(), _parse_policy_version(), policy_allows() (+17 more)

### Community 184 - "test_remediation_c04_cas_shard_boundary.py"
Cohesion: 0.21
Nodes (18): attempt(), fresh_root(), make_directory_link(), make_readable_by_others(), outside_directory(), put_through_a_linked_new_shard(), read_through_a_linked_existing_shard(), same_shard_payload() (+10 more)

### Community 185 - "1. Summary & Changes Implemented"
Cohesion: 0.04
Nodes (123): 1. Summary & Changes Implemented, Owned Files Verified on Code Commit `5923836`, S2-10 M1 (`#162` Minor: Preserving `profile_binding_mismatch` and Normalized `recipient_env_mismatch` Across Spawn-Pin Verification), S2-11 C1-a (`#172` Important: Removing Public Unvalidated Seal Creation from `_profile_seal.py`), S2-11 C1-b (`#172` Critical: Probe/Runner `isolated_home_env` & `CODEX_HOME` Isolation Parity), S2-11 M2 (`#172` Minor: Splitting Mutant `74` into Independent `_MAX_BUDGET_TOKEN_DIGITS` (`74a`) & `MAX_BUDGET_TOKENS` (`74b`)), S2-12 C1-a (`#181` Important: Seal-Boundary Verification of `command_argv`, Byte/Pin Parity, & `CODEX_HOME/auth.json`), S2-12 C1-b (`#181` Critical: `isolate_scratch_home` Congruence, Clean `isolated_home` Tree, & Clean `CODEX_HOME`) (+115 more)

### Community 186 - "Path"
Cohesion: 0.18
Nodes (3): _BasePublisher, _onedrive_reasons(), _rename_noreplace()

### Community 187 - "test_imports.py"
Cohesion: 0.07
Nodes (38): Task 1: Scaffold dự án và hàng rào kiến trúc, _edges(), files_over(), find_fault_hooks(), find_package_cycles(), visit(), find_violations(), _imports() (+30 more)

### Community 188 - "_pinned_perm_check.py"
Cohesion: 0.09
Nodes (9): _pinned_file_identity(), posix_pinned_restore_file_mode(), posix_pinned_stat(), win_pinned_restore_file_acl(), win_pinned_security_descriptor(), integrity_level(), integrity_level_name(), is_app_container() (+1 more)

### Community 189 - "_ControllableOffsetClock"
Cohesion: 0.14
Nodes (4): _ControllableOffsetClock, _OwnerWaitSpy, _pause_near_due_and_wait(), _RecordedWait

### Community 190 - "digest_tree"
Cohesion: 0.13
Nodes (21): _assert_hist_preadmission_fenced(), complete_backups(), fresh_root(), held_blob_moved_behind_a_linked_shard(), hex_of(), make_directory_link(), outside_blob_behind_a_linked_shard(), outside_directory() (+13 more)

### Community 191 - "new_id"
Cohesion: 0.05
Nodes (59): Stage-2 `#8`–`#10` [Minor] — Bounded Keyset Auto-Scan (`>64` SQL Candidates), Wire Parity Diagnostics & SP4-3 O9 Daemon Note, build_default_skill_review_service(), run_daemon_review_scan(), new_id(), CaptureEventRecord, backup_dir_name(), _call_tool(), _publish_auth_overlay() (+51 more)

### Community 192 - "_remove_gate_worktree"
Cohesion: 0.09
Nodes (10): _is_worktree_registered(), _remove_gate_worktree(), _worktree_identity(), _init_temp_git_repo(), test_is_worktree_registered_tolerates_broken_unrelated_worktree_entries(), test_remove_gate_worktree_drops_real_owned_checkout_and_preserves_sentinels(), test_remove_gate_worktree_persistent_lock_fails_fast_and_preserves_phase_failure(), test_remove_gate_worktree_refuses_replaced_reparse_outside_or_registered_targets() (+2 more)

### Community 193 - "_NonOwnerParentPermissions"
Cohesion: 0.12
Nodes (8): PermissionProblem, _make_dir_link(), _NonOwnerParentPermissions, test_r03_staging_rejects_dotdot_journal_id_preexisting_file_and_allows_non0700_parent(), stat_physical_identity(), test_r03_win_stat_physical_reads_link_attrs_from_opened_handle(), _toctou_create(), object_problems()

### Community 194 - "ProducerCaptureGap"
Cohesion: 0.05
Nodes (31): CaptureIngestService, should_evict_outbox_entry(), CapturePrivacyGate, CaptureBatchAck, CaptureHealthSnapshot, CapturePrivacyFilterPort, CaptureStorePort, ProducerCaptureGap (+23 more)

### Community 195 - "tighten_data_root_permissions"
Cohesion: 0.12
Nodes (12): _assert_expected_entry_type(), ensure_no_links_in_tree(), _is_link(), _resolve_pre_identity(), _scandir_below_root(), tighten_data_root_permissions(), _verify_and_secure(), handle_transient() (+4 more)

### Community 196 - "WindowsPublisher"
Cohesion: 0.16
Nodes (11): _move_file_ex(), WindowsPublisher, _winerror(), FlakyMoveFileEx, test_persistent_sharing_violation_is_filesystem_busy(), test_transient_sharing_violation_is_retried(), test_windows_disk_full_maps_to_storage_full(), test_windows_flags_use_write_through() (+3 more)

### Community 197 - "test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths"
Cohesion: 0.08
Nodes (11): _daemon(), _bg(), _on_ready(), _init_restore_env(), _make_dir_link(), _ssh_sig_b64(), _ssh_signer(), test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths() (+3 more)

### Community 198 - ".test_shutdown_drains_with_one_grace_and_closes_transport"
Cohesion: 0.02
Nodes (28): Phụ lục A: Script chẩn đoán (không giới hạn thời gian, đủ JUnit), Phụ lục B: Quy trình đo cặp A/B, Quy tắc bắt buộc (áp dụng cho mọi task), Task 0: Đo baseline cặp A/B và khóa môi trường đo, Task 1: Ổn định các test đang fail hoặc chập chờn dưới tải, Task 3: Kiểm lại toàn bộ sau mỗi batch, Task 4: Biên dịch bytecode lúc cài môi trường gate (chỉ làm sau khi reviewer duyệt), Task 5: Cân lại trọng số shard (làm cuối cùng) (+20 more)

### Community 199 - "test_remediation_c04_r8_backup_files.py"
Cohesion: 0.20
Nodes (15): assert_rest_owner_only(), check_refused(), link_file_outside(), live_state(), loosen(), make_backup(), make_directory_link(), target_file() (+7 more)

### Community 200 - "Path"
Cohesion: 0.07
Nodes (12): LockProbePort, _ReadOnlyPublisherProxy, _ro_db(), _running_serve(), _bg(), _on_ready(), _SpyNoAcquireLocks, _StubOutboxReplay (+4 more)

### Community 202 - "PolicySessionMixin"
Cohesion: 0.17
Nodes (3): SessionBindingRecord, _decode_binding(), PolicySessionMixin

### Community 203 - "test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations"
Cohesion: 0.09
Nodes (5): test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations(), _crash_end(), _pause_once(), _run_with_exec_reject_lstat(), _lstat_exec_reject_eio()

### Community 204 - "core/errors.py"
Cohesion: 0.02
Nodes (74): _is_link_or_non_regular(), _find_in_abs_dirs(), find_ssh_keygen(), _lock(), _OsOutboxFileLock, _unlock(), _write_daemon_config_if_missing(), _write_owner_file() (+66 more)

### Community 205 - "LoopbackTransportError"
Cohesion: 0.11
Nodes (14): connect(), _has_connection_close(), LoopbackTransportError, PinnedConnection, _prepare_capture_request(), _prepare_post_payload(), _prepare_tool_request(), _quiet_close() (+6 more)

### Community 206 - "prepare_review_job"
Cohesion: 0.09
Nodes (57): 3. Per-Item Exclusion Matrix (`build_exclusion_matrix_dataset`), 6. Overall 11-Lens Check (`skills/review-lens/SKILL.md`), 7. Round-1 Finding Remediation Notes (3-Part Fix Notes for `#14`), 8. Stage-2 Codex Finding Remediation Notes (3-Part Fix Notes for `#25`), 9. Stage-2 Round-3 Codex Finding Remediation Notes (3-Part Fix Notes for `#36`), Finding F1 (`Important` — Lens 8 + Lens 10), Finding F2 (`Important` — Lens 10 + Lens 6 + Lens 11), Minor M1 (`Lens 11` — Fallback `source_window_digest` consistency) (+49 more)

### Community 207 - "._check"
Cohesion: 0.09
Nodes (4): Hai điều ghi rõ, C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass, Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification, Task 12: Retention và tombstone

### Community 208 - "inc2_installed_env"
Cohesion: 0.13
Nodes (16): GREEN Verification Gates (Code Commit `600c5ce1225598db129bfbf3b4878dadb203f06c`), 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V1 (P1): Cache Wheel Session-Scoped & Khóa Nội Dung, Global Constraints, Kỹ thuật được phép (chọn theo từng file), frozen_i2_installed_env() (+8 more)

### Community 209 - "toml_tables.py"
Cohesion: 0.16
Nodes (12): _extract_trailing_trivia(), _insert_trivia(), _locate_leaf_slot(), merge_toml_table(), _parse_toml(), _plain_dict(), remove_toml_table(), _validate_path() (+4 more)

### Community 210 - "SkillReviewStorePort"
Cohesion: 0.10
Nodes (3): run_automatic_review_scan(), run_automatic_review_scan(), SkillReviewStorePort

### Community 211 - "inc3_i34_crash_child.py"
Cohesion: 0.30
Nodes (9): _adapters_for(), main(), _mark(), _process_start(), _run_restore_store(), _run_serve_recover(), _on_ready(), _run_serve_recover_stop() (+1 more)

### Community 212 - "test_pre_job_fault_kills_and_reaps_suspended_process"
Cohesion: 0.04
Nodes (19): _make_win32_proxy_kernel32(), _hook_close(), __init__(), _track_non_job_open(), test_pre_job_fault_kills_and_reaps_suspended_process(), _hook_assign(), _hook_close(), _hook_create() (+11 more)

### Community 213 - "Path"
Cohesion: 0.09
Nodes (44): assert_refused_attempt(), cli_or_fail(), ClockRunner, FakeRunner, gate_cli(), gate_run(), load_attempt(), run_with() (+36 more)

### Community 214 - "test_native_hook_config_schema.py"
Cohesion: 0.27
Nodes (17): _checkout(), _expected_argv(), _legacy_applied_claude(), _legacy_object(), _preview(), test_a_checkout_bootstrapped_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_codex_checkout_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_drifted_legacy_claude_bootstrap_is_a_conflict() (+9 more)

### Community 215 - "SP1 đợt 2 · Các quyết định triển khai đề xuất"
Cohesion: 0.29
Nodes (7): D1. Khởi động theo nhu cầu từ phiên owner, D2. Định danh daemon trước khi gửi bí mật, D3. Principal, quyền và bootstrap giữa hai đợt, D5. Deadline, hàng đợi và recovery, D7. Phạm vi công bố tool và nghiệm thu, D8. Gate native và điều kiện trước khi code, SP1 đợt 2 · Các quyết định triển khai đề xuất

### Community 216 - "digest_bytes"
Cohesion: 0.02
Nodes (132): S2-1 F3 (`_custom_spawn_fn` Non-`win32` Guard, Honest `spawned` State, & Zero-Exit Output Gate), S2-5 F1 (`#91` Critical: Binding Executable, Config Files, & Authorized Env to Recipient Profile), S2-5 F8 (`#91` Important: Platform-Guard Audit of Windows-Only Tests in `test_sp4_review_host_profile.py`), S2-9 C1-b (`#147` Critical: Per-Harness `authorized_env` & Directory Scoping + Removal of `CLAUDE_MODEL` Divergence), S2-9 M2 (`#147` Minor: Unbundling Mutants `M8` & `M24b` into Independent Single-Fault Mutants), Strict TDD RED Outputs, build_authorized_profile_binding(), derive_profile_config_digest() (+124 more)

### Community 218 - "Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)"
Cohesion: 0.33
Nodes (5): Câu hỏi cần chủ dự án quyết định, Ghi chú quy trình, Kết luận, Phát hiện, Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs)

### Community 219 - "test_sp2_daemon_leased_attempt_retry.py"
Cohesion: 0.18
Nodes (12): _Faults, _handlers(), _ingest(), _install(), _kept20(), _refresh_jobs(), _refreshed(), test_a_stop_before_the_retry_is_written_leaves_the_job_to_the_next_start() (+4 more)

### Community 220 - "inc2_t8_child.py"
Cohesion: 0.16
Nodes (10): main(), _mark(), _process_start(), _serve(), _on_ready(), fixture_hooks(), use_fixture_store_extensions(), revoke_on_owner() (+2 more)

### Community 221 - "assert_promotion_state_unchanged"
Cohesion: 0.06
Nodes (39): 3. Before / After State Tables (2-Skill Batch Positive Case), 5. Atomic Whole-Batch Refusal Matrix, SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope), Stage-1 F1 (Lens 2 + Lens 10: Preserve commit-time `revision_epoch` on surviving items), Stage-1 F2 (Lens 10 + Lens 11: Unshadowed refusal guards & exact `(code, reason)` oracle assertions), Stage-1 F4 (Lens 6 + §8.7: Signed approval & live recheck for `approve_variant_merge`), Stage-1 Fix Notes (Round-1 `@reviewer` F1–F4, M1–M4), Stage-1 M1 (Lens 10: Backend-driven `capture_state`) (+31 more)

### Community 222 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 223 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 224 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 225 - "OwnerLoop"
Cohesion: 0.19
Nodes (7): Job, accounting và revoke (SP1 đợt 2, Task 8.3), _error_reply_future(), OwnerLoop, submit_reply(), _resolved_reply_future(), OwnerReply, test_loopback_server_reuses_prevalidated_ssl_context()

### Community 226 - "test_stage2_round6_event_refs_digest_tokens_strenum_and_clone"
Cohesion: 0.07
Nodes (18): compute_review_window_digest(), _bypass_active_preflight(), test_stage2_live_sibling_tokens_quota_fallback_policy_and_digest_atomicity(), get_repo_policy(), has_read_acl(), __init__(), test_stage2_round8_post_run_snapshot_tombstone_and_early_window_digest(), factory_a() (+10 more)

### Community 227 - "with"
Cohesion: 0.27
Nodes (17): steps, steps, steps, steps, steps, continue-on-error, if, name (+9 more)

### Community 229 - "NativeHostReceipt"
Cohesion: 0.11
Nodes (16): 3.1 Danh mục nhóm lệnh Authority bắt buộc cấu hình `ask` ở Lớp 2 (§11.3 & I3 plan), 3.2 Neo `NativeHostReceipt` & Quy tắc vô hiệu hóa kép, 3. Lớp 2 (§11.3), 11 nhóm lệnh Authority & Vô hiệu hóa `NativeHostReceipt`, Bản đồ file và hợp đồng dùng chung, Phân công module theo task, SP2-0 · Khóa hợp đồng wire, bảng khảo sát O2/O9, manifest `f83271d` và bảng điểm crash, SP2-2 · Envelope `Event`, privacy filter trước ghi bền, hàng đợi outbox và ACK, SP2-4 · Sổ bàn giao, giới hạn/ngân sách UTF-8, `ServedReceipt` (`C5`), read/resume, replay và khôi phục (+8 more)

### Community 230 - "Path"
Cohesion: 0.13
Nodes (10): _CrossVolumePhysicalFs, _make_dir_link(), test_physical_identity_does_not_follow_links_and_rejects_surrogate_ancestor(), test_physical_identity_missing_file_dir_and_same_path_replacement(), test_posix_append_never_drops_a_record_when_its_lock_stays_contended(), test_posix_publish_no_replace_hardlink_fallback_preserves_late_target(), test_publish_no_replace_preserves_physical_id_and_refuses_late_target(), test_select_apply_staging_dir_same_and_cross_volume_keeps_git_clean() (+2 more)

### Community 231 - "test_t8_closure_wire.py"
Cohesion: 0.22
Nodes (15): _accepted(), _at_size(), _body_len(), _command(), _nested(), _refused(), test_c03_array_length_boundary(), test_c03_body_exactly_at_size_cap_is_accepted() (+7 more)

### Community 232 - "_drive"
Cohesion: 0.20
Nodes (6): _belongs(), _Clock, _drive(), _Scenario, test_c07_overlapping_requests_never_emit_an_ok_sample_with_another_requests_spans(), test_c07_positive_control_sequential_requests_give_ok_samples_with_own_spans()

### Community 234 - "Trace"
Cohesion: 0.15
Nodes (8): error_code(), main(), pin(), Trace, exchange(), hooks(), reserved(), response()

### Community 235 - "inc4_crash_cases.py"
Cohesion: 0.17
Nodes (13): test_doctor_fix_crash_matrix(), _action_map(), _assert_log_rotate_stage_crash(), _assert_projection_swap_crash(), _check_by(), _i44_template(), I44CrashCase, I44Seed (+5 more)

### Community 236 - "Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native"
Cohesion: 0.29
Nodes (7): 2. Cơ chế pin source, khác biệt spec và provenance artifact, 3. Baseline Task 8 và ma trận Gate / OS của Task 9, 4. Verdict Q4 · Kết nối native theo từng host, 5. Đối chiếu §20, bảng crash và giới hạn phải giữ khi đóng, Baseline lịch sử tại pin Task 8 (`3527a99803059cb06b5120cd18edea2e1a828857`), Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native, Ma trận Gate & OS cho commit cuối Task 9 (`codex/sp1-i2-task9`)

### Community 237 - "test_windows_r20_f1_f2_authority_and_sync_durability"
Cohesion: 0.02
Nodes (53): _r18_swap_same_bytes(), test_r54_rollback_post_rename_blocks_acl_and_perm_error_stays_resumable(), _fake_stat(), _flaky_acl(), test_windows_r18_f1_probe_acl_and_post_rename_revert_errors(), _acl_fail(), _acl_swap_tgt(), _acl_then_comp_err() (+45 more)

### Community 238 - "test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning"
Cohesion: 0.03
Nodes (65): Stage-1 M2 (Lens 10: Q25 positive twin), Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`), _append_thread_lock(), atomic_append_no_follow(), _ByHandleFileInfo, _ensure_trusted_dir(), _FileIdInfo, _Filetime (+57 more)

### Community 239 - "_hook_adapter_bridge.py"
Cohesion: 0.16
Nodes (12): AdapterCaptureStatus, strip_forbidden_client_keys(), adapt_native_hook_payload(), _compute_dedup_key(), _extract_native_payload(), _extract_raw_session_id(), prepare_native_hook(), _build() (+4 more)

### Community 240 - "gate-windows-worker"
Cohesion: 0.17
Nodes (15): strategy, strategy, strategy, strategy, if, name, runs-on, strategy (+7 more)

### Community 241 - "_ScandirStatEntryProxy"
Cohesion: 0.11
Nodes (3): _ScandirIterProxy, _ScandirStatEntryProxy, _symlink_mode_stat()

### Community 242 - "test_t8_closure_privacy_r5_shapes.py"
Cohesion: 0.38
Nodes (10): _filtered(), _kv_with(), _patch(), test_r5_added_fixed_shape_is_applied_to_every_match(), test_r5_added_key_value_alternative_shape_is_applied(), test_r5_positive_control_unpatched_text_without_a_match_is_kept(), test_r5_wider_shipped_auth_header_rule_redacts_new_matches(), test_r5_wider_shipped_auth_scheme_rule_redacts_new_matches() (+2 more)

### Community 243 - "test_i4_a1_a2_job_lifecycle.py"
Cohesion: 0.01
Nodes (212): enqueue(), find_active_doctor_job(), retry_backoff(), blob_path(), StorageDoctorReader, _post_tls(), _restore_msg(), _ro_db() (+204 more)

### Community 244 - "_continuity_schema.py"
Cohesion: 0.18
Nodes (11): 2. Sibling Sweep, apply_capture_store_v6(), apply_continuity_store_v7(), _create_continuity_tables(), _create_link_table(), _create_sweep_table(), _definitions(), _drop_legacy_copies() (+3 more)

### Community 245 - "test_t8_review_p01_n01_linear.py"
Cohesion: 0.18
Nodes (15): _corpus(), _filter(), _long_hit(), _long_miss(), _policy(), _short_twin(), test_n01_n1_64_kib_text_of_many_wrapped_tokens_is_fast(), test_n01_n1_one_64_kib_token_peak_memory_is_small() (+7 more)

### Community 247 - "test_pin_checked_before_any_http"
Cohesion: 0.12
Nodes (6): make_expired_leaf_server_ctx(), make_missing_ip_san_server_ctx(), _make_server_ctx(), make_wrong_ca_server_ctx(), test_pin_checked_before_any_http(), intercept_wrap_peercert()

### Community 248 - "os/workspaces.py"
Cohesion: 0.11
Nodes (20): canonical_remote_locator(), _file_locator(), _fold(), _host_port(), _invalid(), _is_absolute(), _is_within_checkout(), _locator() (+12 more)

### Community 249 - "ports/skill_review.py"
Cohesion: 0.16
Nodes (5): _invalid(), _require_bool(), _require_str(), ReviewProfileVerdict, ReviewRunnerPort

### Community 250 - "SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive"
Cohesion: 0.25
Nodes (7): 2. R15-02 · P3 — Exact Runnable Commands, Honest Excerpt Labeling & Un-Elided Raw Archive (`mutants_r16.log`, `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md`), 3.1 `Mutant 1` (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`), 3.2 `Mutant R15-01` (`src/superbrain/storage/_skill_models.py:188` empty `harness_notes` `""` -> `None`), 3.3 Case A `Mutant 2a`, `2b1`, `2b2`, `2c` (`mutants_r16.log:145-911`) & Post-Revert Pytest GREEN (`mutants_r16.log:913-924`), 3. Isolated Mutation Receipts & Exact Runnable Commands (Full Un-Elided Logs in `mutants_r16.log`), 4. Final GREEN & Static Checks (strictly after final code/test edit & all restorations), SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive

### Community 251 - "ports/skills.py"
Cohesion: 0.05
Nodes (34): 3.9 Kiểm soát DTO có cấu trúc ở tầng `application/` (lót đường Dashboard chỉ-đọc), 6. Minor #1 (M1) — Trailing Control Characters & Unicode Casefold in JSON Schema, 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`), 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), SP3-1 · Khóa wire v2 và mô hình miền, decode_skill_resource_bytes(), _parse_resources(), parse_skill_draft() (+26 more)

### Community 252 - "RealPytestRunner"
Cohesion: 0.26
Nodes (5): RealPytestRunner, reasons_naming(), run_gate_on(), test_a_run_with_a_non_strict_xpass_is_not_accepted(), test_passes_and_expected_failures_are_still_classified_as_such()

### Community 253 - "map_os_error"
Cohesion: 0.21
Nodes (6): _is_disk_full(), map_os_error(), OsLockFactory, _OsLockHandle, _Overlapped, _probe_held_os()

### Community 254 - "_AdmittedOwnerSession"
Cohesion: 0.04
Nodes (6): _AdmittedOwnerSession, _claim_and_submit_job(), dispatch_worker_command(), scan_continuity_if_due(), schedule_continuity_tasks(), step_owner_work()

### Community 255 - "run_sp2_doctor_probes"
Cohesion: 0.17
Nodes (10): Implemented Modules (All New/Changed `src/` Files `<= 600` Lines), _candidate_checkouts(), probe_outbox_readonly(), probe_sp2_layer2_readonly(), probe_sp2_store_readonly(), run_sp2_doctor_probes(), Sp2GapStatus, Sp2OutboxStatus (+2 more)

### Community 256 - "contextlib"
Cohesion: 0.02
Nodes (65): _trace_abort_all(), _trace_finish(), _trace_join(), _trace_holders(), _trace_started(), digest(), main(), pin() (+57 more)

### Community 257 - "MockTlsServer"
Cohesion: 0.12
Nodes (5): MockHttpRequest, MockTlsServer, test_wrong_identity_receives_only_probe(), make_handler(), _handler()

### Community 258 - "test_t8_closure_privacy_r4_literals.py"
Cohesion: 0.35
Nodes (7): _filtered(), optional_literal_shape(), test_r4_added_key_value_alternative_ending_in_escape_then_literal_is_redacted(), test_r4_added_shape_with_optional_literal_redacts_both_spellings(), test_r4_escape_alternative_near_misses_are_kept(), test_r4_optional_literal_shape_near_misses_are_kept(), _with_alternative()

### Community 259 - "_key"
Cohesion: 0.15
Nodes (13): _on_stat(), _wrapped(), _plant_squatter_hook(), _plant_once(), racing_mkdir(), racing_os_mkdir(), racing_rename(), racing_rename_dir() (+5 more)

### Community 260 - "_same_key_run"
Cohesion: 0.18
Nodes (11): _full(), _same_key_run(), test_e01_overlapping_same_key_calls_never_emit_an_accepted_mixed_sample(), test_e01_request_starting_after_flush_cannot_replace_the_flushed_requests_sample(), run(), test_e01_sequential_same_key_calls_keep_both_request_identities_and_clean_samples(), test_e01_cached_same_key_replay_never_reuses_the_previous_calls_owner_spans(), test_e01_fresh_sequential_same_key_requests_still_have_complete_measured_spans() (+3 more)

### Community 261 - "test_s2_r19_f2_receipt_batch_post_replace_inspect_and_inplace_edit"
Cohesion: 0.11
Nodes (8): _fail_second_persist(), _stub_probe(), test_s2_r16_m7_m8_m10_rollback_error_pre_neutralize_and_json_digits(), _fail_second_persist(), _stub_probe(), test_s2_r19_f2_receipt_batch_post_replace_inspect_and_inplace_edit(), _stub_probe(), _install_spies()

### Community 262 - ".get_proposal"
Cohesion: 0.17
Nodes (4): decode_manifest(), _as_int(), _corrupt(), _holder_uuid()

### Community 263 - "Super-brain2 Parallel Development Implementation Plan"
Cohesion: 0.17
Nodes (12): A · Tiếp tục và đóng Task 6b, C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim, Global Constraints, Ngân sách full gate, Phân công có thể bắt đầu song song, Phần có thể làm song song sau SP1 đợt 2, Quy tắc tích hợp, Quyết định ngày 01/12/2026 cho các mốc nội bộ trên Windows (+4 more)

### Community 265 - "steps"
Cohesion: 0.26
Nodes (12): EVENT_BASE, EVENT_NAME, steps, steps, env, id, if, name (+4 more)

### Community 266 - "harness/__init__.py"
Cohesion: 0.08
Nodes (22): 11-Lens Self-Audit, SP2-5 Pre-Review Note (11-Lens Self-Audit on `sp2-5-adapters-m1`), _codex_rule_file_digests(), compute_checkout_config_digest(), _json_loads_mapping(), ClaudeCodeCaptureAdapter, CodexCaptureAdapter, adapt_harness_event() (+14 more)

### Community 267 - "pytest"
Cohesion: 0.03
Nodes (62): TargetBasePrecondition, _b64u(), compute_init_request_digest(), int_field(), invalid_input(), mapping_field(), parse_ssh_public_key(), strict_b64url_decode() (+54 more)

### Community 268 - ".on_stage_store"
Cohesion: 0.13
Nodes (13): Stage-2 `#2` [Important] — Store Restore Live-Task Verification (§8.10:905) & `succeeded_*` > `history_unknown` Precedence (§8.10:903), Stage-2 R2 `#2` [Important] — Authoritative Nullable `tasks` Binding Verification on Store Restore, Stage-2 R3 `#2` [Important] — Fail Closed on Equal Unresolved/Ambiguous Null Bindings During Store Restore, 3.1 `brain.db` `v14` (`STORE_V14_MIGRATION`) & Restore, 3.2 `policy.db` `v11` (`POLICY_V11_MIGRATION`) & Restore, 3. Exact SP3 / SP4 Interfaces & Schema Surface, _cancel_pending_jobs_for_marked_tasks(), _collect_slot_window_task_meta() (+5 more)

### Community 269 - "test_a_retry_in_a_new_process_syncs_cas_before_the_ref"
Cohesion: 0.28
Nodes (7): FailingParentSync, held(), store(), test_a_retry_in_a_new_process_syncs_cas_before_the_ref(), observed(), test_a_retry_whose_cas_resync_fails_again_fails_and_records_no_ref(), test_the_put_after_a_failed_resync_syncs_cas_again()

### Community 270 - "os_adapters"
Cohesion: 0.02
Nodes (149): 5.1 Thứ tự phụ thuộc với SP1 Đợt 3 (`I3`), Finding `#6` [Important] — Store `v13 -> v14` Migration `born_restore_epoch` Preserved from `restore_epoch.json`, Round-3 `#1` [Important] — Bidirectional Restore-Merge Precedence (`live=succeeded_* > staged=history_unknown`) & Intermediate Snapshot Oracles, Xử lý review kế hoạch SP1 đợt 3 và SP2 · 18/11/2026, Đối chiếu 11 lens, Bảng đối chiếu 11 Lens (gồm cả bề mặt mới thêm của bản sửa), Review và xử lý kế hoạch SP2 (`SP2-R1`..`SP2-R12`) · 18/11/2026, Fix Note · Re-review SP3-0 Vòng 5 (R5-01..R5-03) (+141 more)

### Community 271 - "gate-macos-aggregate"
Cohesion: 0.18
Nodes (10): env, T9_TEST_SEAL_R19_SHA256, if, name, needs, runs-on, timeout-minutes, jobs (+2 more)

### Community 272 - "sqlite_error"
Cohesion: 0.02
Nodes (55): 1. Invariant, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 1 (P2) — `events_since_agent` Must Track Cumulative Committed Events Since the Last Agent Write, SP2-4 Review Fix Note (`b7c35b9` -> Remediation Round 6), advance_producer_watermark(), evaluate_session_liveness(), _parse_iso_utc(), extract_long_running_checkpoint() (+47 more)

### Community 273 - "BrainError"
Cohesion: 0.02
Nodes (113): 1. P1 (I8) — Explicit Handoff `artifact_kind` Preservation Across Normalization, Pre-Queue Admission, and Legacy HMAC Verification, Contract dùng chung, parse_capture_batch_ack(), _parse_resume_ref(), _parse_seen_refs(), admit_prequeue_request(), parse_skill_proposal_ref(), validate_json() (+105 more)

### Community 274 - ".path"
Cohesion: 0.16
Nodes (14): _make_dir_link(), _act(), _act2(), _flip_action(), _do(), _do(), _do(), _vanish_recreate_junction() (+6 more)

### Community 275 - "test_win32_failed_child_setup_releases_owned_resources"
Cohesion: 0.21
Nodes (6): popen(), test_win32_failed_child_setup_releases_owned_resources(), capture_child(), remember_job(), test_win32_second_pump_start_failure_rolls_back_child(), capture_child()

### Community 276 - "Phát hiện"
Cohesion: 0.20
Nodes (10): Báo cáo review độc lập SP3-0, F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7, F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống, F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất, F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Phát hiện (+2 more)

### Community 277 - "Phát hiện cần xử lý"
Cohesion: 0.20
Nodes (10): Báo cáo re-review độc lập SP3-0 · Vòng 2, Kết quả đối chiếu F1–F6, Phát hiện cần xử lý, Phạm vi, R2-01 · P1 · Restore cả hai kho thiếu quy tắc thu hồi skill không hết hạn, R2-02 · P2 · Quy tắc từ chối epoch cũ loại cả revision còn trong snapshot, R2-03 · P2 · Fixture O5 buộc đề cử lesson chưa active, R2-04 · P1 · Đường khôi phục activation bỏ ngỏ kiểm quyền hiện hành (+2 more)

### Community 278 - "datetime"
Cohesion: 0.14
Nodes (3): PolicyAccountingPort, _bad_kinds_tx(), _bad_limit_tx()

### Community 279 - "worker"
Cohesion: 0.33
Nodes (9): worker(), close(), commit(), connect(), execute(), rollback(), span(), wrap() (+1 more)

### Community 280 - "test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order"
Cohesion: 0.24
Nodes (10): _Case, test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order(), _at(), _before_endpoint_publish(), _finish(), _on_ready(), _owner_stop(), _quiesce() (+2 more)

### Community 281 - "review_web_entry.py"
Cohesion: 0.05
Nodes (15): ReviewSession, open_review_web_server(), _extract_session_cookie(), _HttpReject, ReviewWebServer, _security_headers(), _raw_http(), _redeem_session() (+7 more)

### Community 282 - "test_r55_pinned_file_permission_helpers"
Cohesion: 0.14
Nodes (9): _mut_on_bak_move(), test_r34_04_posix_ensure_dir_on_volume_fstat_oserror_maps_to_brain_error_and_closes_fds(), _fake_close(), _fake_fstat(), _fake_mkdir(), _fake_open(), test_r55_pinned_file_permission_helpers(), _probe_move_before_set() (+1 more)

### Community 283 - "test_t8_closure_prequeue.py"
Cohesion: 0.24
Nodes (8): reconstruct_queued_call(), _canonical(), _content(), _non_canonical_variants(), _produced(), test_c02_non_canonical_encoding_of_same_content_is_integrity_failure(), test_c02_positive_control_real_producer_payload_reconstructs(), test_c02_tool_or_scope_disagreeing_with_payload_is_integrity_failure()

### Community 285 - "open_session"
Cohesion: 0.22
Nodes (9): open_session(), _open(), _pid_of(), _process_gone(), test_mcp_session_keeps_split_chunks_one_frame(), test_mcp_session_large_frame_after_large_diagnostics_gets_response(), test_mcp_session_response_timeout_carries_diagnostics(), test_mcp_session_write_to_child_not_reading_is_bounded_and_close_ends_it() (+1 more)

### Community 286 - "portability"
Cohesion: 0.22
Nodes (8): jobs, portability, name, permissions, contents, if, needs, runs-on

### Community 287 - "_wire_catalog.py"
Cohesion: 0.23
Nodes (7): ToolCatalog, ToolSpec, build_catalog(), _build_defs_closure(), _clone_catalog(), _collect_local_def_refs(), _read_schema_bytes()

### Community 288 - "test_outbox_r9_ack_cursor_bounds.py"
Cohesion: 0.27
Nodes (7): _ack(), _enqueue_hook(), _mk_event(), _stream_dir(), test_r9_p1_sparse_ack_boundary_v3_upgrade_retry_and_new_enqueue(), test_r9_p1_v3_boundary_upgrade_via_pending_binding_and_gap_and_ack_page_cap(), _write_cursor_json()

### Community 289 - "OsAdapters"
Cohesion: 0.03
Nodes (103): Bảng đo T01–T25 + file đã sửa (`diag-remediate-v11/py3.14` & `py3.11`, tổng thời gian `testcase` theo file), 6. Important #4 (I9) — Frozen `bd4ef4b` Version Fence Contract & Probe Oracle, Task 2 · Schema, principal và policy authority, Task 6 · Daemon và loopback admission, Ghi chú và tiêu chí riêng theo nhóm, reset_signers(), ResetReport, kernel_store_extensions() (+95 more)

### Community 290 - "test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper"
Cohesion: 0.18
Nodes (7): is_managed_group(), test_a_command_that_only_mentions_the_hook_module_is_not_managed(), _hook_strings(), test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper(), _check_tamper(), _mut_json(), _fn()

### Community 291 - "host_version.py"
Cohesion: 0.23
Nodes (5): _parse_version_line(), probe_installed_host_version(), probe_observed_host_versions(), probe_windows_codex_appx_version(), run_host_version_command()

### Community 292 - "Phát hiện"
Cohesion: 0.25
Nodes (8): Báo cáo re-review độc lập SP3-0 vòng 3, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 2, R3-01 · P1 · Restore khi mất policy sống chưa bảo toàn thu hồi skill, R3-02 · P1 · Restore kho chính có thể tái áp activation từ grant của đời kho cũ, R3-03 · P2 · Ca full ref đang ghim đúng bản head nên bỏ lọt lỗi, R3-04 · P2 · Contract ReadAck skill chưa chốt digest bắt buộc

### Community 293 - "test_stop_before_ready_does_not_depend_on_background_event_conversion"
Cohesion: 0.22
Nodes (5): fail_second_start(), test_stop_before_ready_does_not_depend_on_background_event_conversion(), before_publish(), fire(), start()

### Community 294 - "GIT_CONFIG_COUNT"
Cohesion: 0.54
Nodes (8): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, env, env, env, env, env

### Community 296 - "test_doctor_snapshot_groups_and_durability_tier"
Cohesion: 0.07
Nodes (36): _spy_read_snapshot(), _check_by(), _checks_in(), _deny_read_access(), _eacces(), _forbid_network(), _grant_wide_access(), _init_root() (+28 more)

### Community 297 - "verify_enrolled_signer_signature"
Cohesion: 0.13
Nodes (16): Stage-2 Round-5 F2 (Lens 4, 6, 8, 10: Pre-existing unpinned Delivery stops serving `DORMANT` variants), Stage-2 Round-5 F4 (Lens 4, 6, 10: Enforce enrolled `SignerRecord.public_key` & `key_digest` in `_verify_signed_approval`), Stage-2 Round-5 F7 (Lens 10: Non-coincident `promotion_queue` ranking & deterministic tie-break oracle + mutant), Stage-2 Round-5 Fix Notes (`@codex-reviewer` `#51` F1–F7, M1–M2 & `@reviewer` `#47` failure-only drift), Stage-2 Round-5 M1 (Lens 3, 4, 10: Reserved collision keys tested across batch, merge, and default switch builders), Stage-2 Round-5 M2 (Lens 10, 11 / §20 case 15: Traceable commands, `superbrain.__file__`, & artifact digests in §7), Stage-2 Round-6 F1 (Lens 4, 6, 10: `create_delivery` enforces `prepare_task` nomination; Delivery retry tracks live eligibility), Stage-2 Round-6 F3 (Lens 4, 10: `record_usage` updates live `reuse_read_ack_count` on `SkillScope.PROJECT` heads) (+8 more)

### Community 299 - "FailingParentSync"
Cohesion: 0.20
Nodes (6): FailingParentSync, test_a_real_io_error_from_the_directory_sync_primitive_fails_the_put_and_is_retried(), test_an_unsupported_directory_sync_degrades_without_failing_the_put(), test_retry_after_a_failed_cas_sync_syncs_cas_again_before_returning(), test_retry_through_store_content_syncs_cas_before_the_ref_is_written(), observed()

### Community 300 - "test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access"
Cohesion: 0.24
Nodes (3): _read_from_wheel(), test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access(), __enter__()

### Community 301 - "_handoff_types.py"
Cohesion: 0.09
Nodes (18): _seq(), _check_keys(), HandoffClosedChange, HandoffConstraint, HandoffConstraintChange, HandoffDecision, HandoffLongRunning, HandoffNextAction (+10 more)

### Community 302 - "test_t8_closure_privacy_r3_casefold.py"
Cohesion: 0.29
Nodes (5): added_shape(), _filtered(), test_r3_added_case_insensitive_fixed_shape_is_redacted_on_both_branches(), test_r3_added_case_insensitive_shape_near_misses_are_kept(), test_r3_existing_case_insensitive_key_value_rule_matches_folded_spelling()

### Community 303 - "inc3_crash_cases.py"
Cohesion: 0.09
Nodes (46): _context(), _seed_interrupted_apply(), _interrupt_second(), test_apply_journal_crash_matrix(), test_case_107_corrupt_backup_halts_rollback_recovery_required(), test_interrupted_rollback_resume_after_crash_through_wheel(), test_matrix_detects_omitted_i33_crashpoint(), test_positive_control_apply_succeeds_without_fault_env() (+38 more)

### Community 304 - "windows"
Cohesion: 0.29
Nodes (7): run, windows, shell, defaults, if, runs-on, timeout-minutes

### Community 305 - "_skill_delivery_store.py"
Cohesion: 0.08
Nodes (13): Class 1: SP3 Port/Store Structural Protocol Conformance (`src/`), has_unresolved_pin_loss_sql(), list_active_candidates_sql(), list_pins_for_repo_sql(), read_delivered_skill_items_sql(), read_skill_delivery_item_sql(), read_skill_get_result_sql(), record_skill_delivery_tx() (+5 more)

### Community 306 - "continuity_refresh_handler"
Cohesion: 0.20
Nodes (4): continuity_refresh_handler(), _RuntimeLike, WorkerJobContext, stage_worker_observed_output()

### Community 307 - "SP2 Host Capture Matrix, Budgets & Coordinated Schema/Crash Contract (O2/O9 Baseline)"
Cohesion: 0.15
Nodes (13): 1.1 Phiên bản & bằng chứng quan sát được (read-only), 1.2 Ma trận trường quan sát O2/O9 theo từng loại dữ liệu (`unknown` / `unavailable` fail-closed), 1. Bảng nền host đã xác minh & Ma trận Capture O2/O9 (`Claude Code` & `Codex`), 2.1 Danh tính phiên gắn kép hai kho (`session_ref`), 2.2 Hồ sơ người nhận theo đoạn phiên (`SessionSegment`), 2.3 Phân loại `ExposureEvidence` trên từng `Event` / item (§7.2, §8.10), 2. Hồ sơ người nhận theo `SessionSegment` & Bằng chứng tiếp xúc `ExposureEvidence` (§7.2, §8.10), 4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4) (+5 more)

### Community 308 - "test_any_exception_from_the_real_probe_is_a_reason"
Cohesion: 0.19
Nodes (6): GreenRunner, assert_refused_naming(), run_gate_green(), test_any_exception_from_collect_environment_is_a_reason(), broken(), test_any_exception_from_the_real_probe_is_a_reason()

### Community 310 - "retry-safe-sqlite-migration-check"
Cohesion: 0.33
Nodes (5): Pitfalls, Procedure, retry-safe-sqlite-migration-check, Verification, When to use

### Community 311 - "test_remediation_i2_t3_privacy.py"
Cohesion: 0.35
Nodes (7): _filtered_text(), test_empty_or_raw_at_username_credential_like_url_never_keeps_the_password(), test_empty_or_raw_at_username_forms_stay_linear_and_never_keep_the_password(), test_long_username_credential_like_url_never_keeps_the_password(), test_ordinary_prose_using_the_word_token_is_preserved(), test_recognised_auth_scheme_credential_is_redacted_whatever_its_charset(), test_very_long_username_is_refused_or_redacted_in_linear_time()

### Community 313 - "gate-windows-aggregate"
Cohesion: 0.33
Nodes (6): if, name, needs, runs-on, timeout-minutes, gate-windows-aggregate

### Community 314 - "matrix"
Cohesion: 0.40
Nodes (6): os, python, strategy, fail-fast, matrix, strategy

### Community 315 - "with"
Cohesion: 0.33
Nodes (6): with, fetch-depth, if-no-files-found, name, path, version

### Community 316 - "test_mcp_session_finish_fails_when_descendant_holds_stderr"
Cohesion: 0.42
Nodes (7): _assert_alive_then_end(), test_inc2_child_close_is_bounded_when_descendant_holds_stdout(), test_mcp_session_close_is_bounded_when_untracked_descendant_holds_stderr(), test_mcp_session_finish_fails_when_descendant_holds_stderr(), test_paused_child_teardown_is_bounded_when_descendant_holds_stdout(), _pause_and_resume(), _wait_for_pid()

### Community 317 - "_kernel_approval.py"
Cohesion: 0.03
Nodes (56): canonical_utc(), effective_risk(), RecoveryGrant, ApplyTurnIntent, active_signers(), _check_signer(), consume_approval(), _decode_signer() (+48 more)

### Community 318 - "Stage-2 Round-7 Fix Notes (`@codex-reviewer` `#82`: F1–F6, M1–M2)"
Cohesion: 0.20
Nodes (9): Stage-2 Round-7 F1 (Lens 2, 4, 6, 10: Preserve `issued_scope`/`issued_status` on `ServedReceiptRecord` & deduplicate `read_ack_id` globally), Stage-2 Round-7 F2 (Lens 4, 5, 10: Emit `ServedReceiptRecord` on every `ok` `get_artifact`, refresh dormancy at active `OWNER` delivery issuance, & isolate explicit receipts), Stage-2 Round-7 F3 (Lens 4, 6, 11: Unify threshold-policy compatibility across `evaluate_default_switch` and `apply_default_switch`), Stage-2 Round-7 F5 (Lens 4, 7, 8: Absolute POSIX paths inside Markdown emphasis `**...**`, `*...*`, `~~...~~` & angle brackets `<...>`), Stage-2 Round-7 F6 (Lens 10, 11: Self-contained RED, artifact SHA-256 digests, & complete portable mutation runner in §7), Stage-2 Round-7 Fix Notes (`@codex-reviewer` `#82`: F1–F6, M1–M2), Stage-2 Round-7 M1 (Lens 10: Unshadowed `has_read_ack` guard & live pre-supersession `PROJECT` head ack in queue test), Stage-2 Round-7 M2 (Lens 6, 8, 10: Multi-skill Delivery `(A, B)` single-ref retrieval, reversed order, omitted ref, & unnominated ref `C` per `§20 case 99`) (+1 more)

### Community 319 - "Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7"
Cohesion: 0.40
Nodes (4): Finding mới, Kết luận, Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7, Đối chiếu nhanh N1–N7

### Community 320 - "Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3"
Cohesion: 0.40
Nodes (4): Finding, Ghi chú, Kết luận, Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3

### Community 321 - "Review vòng 5 (đóng) · Plan SP1 đợt 2"
Cohesion: 0.40
Nodes (4): Finding còn lại, Kết luận, Review vòng 5 (đóng) · Plan SP1 đợt 2, Tổng kết các vòng

### Community 322 - "test_slow_header_exact_deadline_boundary_cases"
Cohesion: 0.15
Nodes (5): feed_frame(), socket_pair(), test_slow_header_exact_deadline_boundary_cases(), tracking_socket_pair(), TrackingSocket

### Community 323 - "SP4 Owner-Locked §19 Decisions, Digests & Runtime Interfaces (`2026-12-07`)"
Cohesion: 0.29
Nodes (4): 1. Pinned Commits, Contract Digests & Schema Versions, 2. Locked §19 Owner Decisions (`2026-12-07`), Pinned O9 Host Receipt Verdicts (`win32`, `sp4-o9-local-observer-v1`), SP4 Owner-Locked §19 Decisions, Digests & Runtime Interfaces (`2026-12-07`)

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

### Community 330 - "_proposal_codec.py"
Cohesion: 0.27
Nodes (7): _decode_acl_chunks(), _decode_legacy_missing_hold(), _encode_acl_chunks(), _encode_journal_file(), encode_manifest(), encode_proposal(), _strict_opt_bool()

### Community 331 - "FakeClock"
Cohesion: 0.22
Nodes (3): FakeClock, test_loopback_server_handshake_timeout_keeps_earlier_stop_cutoff(), test_loopback_server_handshake_timeout_uses_one_second_absolute_cap()

### Community 333 - "_arm_cancel_on_delivery"
Cohesion: 0.70
Nodes (5): _arm_cancel_on_delivery(), _pause_once_for_cancel(), _wrapped_done(), _wrapped_set_exception(), _wrapped_set_result()

### Community 334 - "test_gate_serial_phase.py"
Cohesion: 0.08
Nodes (35): budget_reason(), Call, _extract_usefixtures_names(), FakeClock, _junit_for_shard(), _pytest_calls(), _pytest_phase(), _run_shards() (+27 more)

### Community 335 - "evaluate_takeover_edit_gate"
Cohesion: 0.32
Nodes (5): evaluate_takeover_edit_gate(), HandoffTakeoverEditDecision, test_takeover_edit_gate_scopes_not_stored_policy_to_open_handoff_takeover(), gate(), gate()

### Community 336 - "test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed"
Cohesion: 0.20
Nodes (9): classify_exposure_evidence(), _invalid(), should_open_new_segment(), _apply_plan_targets(), _make_checkouts(), test_bootstrap_capture_hook_command_matches_hook_entry_cli_contract(), test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed(), test_claude_and_codex_scoped_transcript_reader_isolates_checkout_session_and_rejects_unsafe_paths() (+1 more)

### Community 337 - "test_deadline_cleanup_probe_rejects_pre_resume_timeout"
Cohesion: 0.20
Nodes (3): test_deadline_cleanup_probe_rejects_pre_resume_timeout(), test_expired_run_and_cleanup_budgets_win32(), _slow_capture()

### Community 338 - "_skill_review_lifecycle.py"
Cohesion: 0.11
Nodes (23): 3. Stage-2 Codex Review `#316` 3-Part Fix Notes (`#1`–`#10`), 5. Stage-2 Codex Review `#325` 3-Part Fix Notes (`#1`–`#6` + Minors), Stage-2 `#1` [Critical] — Current-UTC-Bucket, Enabled-Quota & Live-Reservation Validation at Worker Invocation, Stage-2 `#4` [Important] — Active Lease Requirement, Per-Attempt Settlement Isolation & Explicit `review_invocation_id` Verification, Stage-2 `#5` [Important] — Idempotent Post-Terminal Settlement Resume & Restart Reconciliation, Stage-2 `#6` [Important] — Release Quota Reservation on `stage_blob` Failure in Direct Admission, Stage-2 R2 `#1` [Critical] — Atomic Rollover Preconditions & Rollback on `reserve_invocation` Failure, Stage-2 R2 `#4` [Important] — Exact `settlement_json` & Coercion-Origin Validation in `_matches_terminal_retry` (+15 more)

### Community 340 - "Kết quả O11a qua OpenRouter"
Cohesion: 0.29
Nodes (6): Kết quả chấm cuối O11a/b, Kết quả O11a qua OpenRouter, Kết quả O11a sau nhắc và thay môi trường O11b, Lượt làm rõ M3 và chẩn đoán Codex, O11a/b · Receipt review ngày 05/12/2026, Đính chính cấu hình Claude Code

### Community 342 - "Fix Note · Review độc lập SP3-0 (F1–F6)"
Cohesion: 0.25
Nodes (8): F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7), F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống (§8.8), F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt `manual_submission` (§8.11), F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Fix Note · Review độc lập SP3-0 (F1–F6), Kiểm tra phần mới sửa & trạng thái đồng bộ SP2-5

### Community 343 - "LedgerEntry"
Cohesion: 0.07
Nodes (25): Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution, LedgerEntry, _corrupt(), _meta_int(), _meta_opt_str(), _meta_str(), ProposalProjectionHandler, FieldLineageProjection (+17 more)

### Community 345 - "MonkeyPatch"
Cohesion: 0.16
Nodes (14): _fsync_directory(), full_fsync(), directory_fd_from_a_file(), fail_full_fsync(), full_fsync(), FakeFcntl, file_fd(), spy_fsync() (+6 more)

### Community 350 - "WorkspaceBinding"
Cohesion: 0.05
Nodes (22): Finding mới, Ghi chú, Kết luận, Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài, Bản đồ file và phụ thuộc, Phạm vi và handoff, Review Focus, SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan (+14 more)

### Community 367 - "test_t8_closure_privacy_r5_paths.py"
Cohesion: 0.39
Nodes (4): _filtered(), test_r5_path_pattern_spelling_is_enforced(), test_r5_path_pattern_spelling_is_enforced_alongside_the_default_list(), test_r5_unenforceable_path_pattern_is_refused_at_policy_build()

### Community 370 - "Bàn giao SP1 đợt 1: nền tảng storage"
Cohesion: 0.29
Nodes (7): Bàn giao SP1 đợt 1: nền tảng storage, Bảng crash và các tình huống storage, Bằng chứng và tiếp tục, C01–C08 sau remediation, Các giới hạn phải giữ khi đóng, Môi trường và receipt, Phạm vi

### Community 371 - "Báo cáo re-review độc lập SP3-0 vòng 5"
Cohesion: 0.29
Nodes (7): Báo cáo re-review độc lập SP3-0 vòng 5, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 4, R5-01 · P1 · Mở khóa đã duyệt có thể áp sang snapshot chưa đối soát, R5-02 · P2 · Recovery activation còn trỏ tới tên khóa DR đã thay thế, R5-03 · P2 · Fixture DR chưa kiểm việc giữ handoff và chiếu lại replay

### Community 373 - "JsonValue"
Cohesion: 0.04
Nodes (44): 3.3 Unified Admission & Wire Surface, I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking, _invalid(), _raise_bad_bool(), render_current(), _scope_action_for_stored(), _render_episode(), _decode_scope() (+36 more)

### Community 376 - "SP3-6 Codex Round 18 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts"
Cohesion: 0.29
Nodes (6): 2. R18-02 · P3 — Separate Restore Statements from Pytest-Only Archive Line Ranges (`docs/reviews/2026-12-05-sp3-6-codex-r14..r16-fix-note.md`), 3. R18-03 · P2 — Isolated Clean-Worktree Behavioral Mutations Against Committed `3e45bad1` (`mutants_r19.log`), 4.1 Pre-Mutant Static Checks & Suite Run on Commit 1 (`3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca`), 4.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r19.log`), 4. Verification Summary & Detached-Worktree Mutation Receipts, SP3-6 Codex Round 18 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

### Community 377 - "Báo cáo re-review độc lập SP3-0 vòng 7"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 7, Giới hạn, Phát hiện, Phạm vi và xác minh, R7-01 · P2 · Fixture gán đổi epoch cho thao tác restore riêng policy, R7-02 · P2 · Oracle không đọc CAS mâu thuẫn với việc dựng handoff L0

### Community 380 - "SP3-0 · Fix note sau review toàn bộ SP3"
Cohesion: 0.40
Nodes (4): F6 · Receipt khi đọc skill, Rà mã sản phẩm SP3-1, Rà độc lập gói A, SP3-0 · Fix note sau review toàn bộ SP3

### Community 381 - "_is_link"
Cohesion: 0.43
Nodes (4): _fast_abs_str(), is_link(), _is_link(), _is_link_str()

### Community 386 - "ErrorCode"
Cohesion: 0.03
Nodes (82): _discard_stage(), _missing_error(), publish_new_owner_file(), _read_checked_file_bytes(), read_client_ca(), read_client_credential(), read_client_endpoint(), read_client_profile() (+74 more)

### Community 390 - "Báo cáo re-review độc lập SP3-0 vòng 4"
Cohesion: 0.67
Nodes (3): Báo cáo re-review độc lập SP3-0 vòng 4, Bằng chứng và giới hạn, Phạm vi và kết quả vòng 3

### Community 400 - "Stage-2 Round-9 Fix Notes (`@codex-reviewer` `#119`: F1–F5, M1)"
Cohesion: 0.40
Nodes (5): Stage-2 Round-9 F2 (Lens 4, 7, 8: Enforce `_has_restricted_lineage` uniformly across reads, deliveries, discovery, queue, and defaults), Stage-2 Round-9 F3 (Lens 2, 4: Validate only `DORMANT` rows in `restore_dormant_variant` and isolate `REJECTED` historical siblings), Stage-2 Round-9 F5 (Lens 7, 10, 11: Upgrade mutation runner to strict JUnit XML call-phase failure parsing), Stage-2 Round-9 Fix Notes (`@codex-reviewer` `#119`: F1–F5, M1), Stage-2 Round-9 M1 (Lens 6, 10: Enforce same-group `grp-beta` variant fixture for `SkillPinRecord` in revocation test)

### Community 424 - "Báo cáo re-review độc lập SP3-0 vòng 6"
Cohesion: 0.40
Nodes (5): Báo cáo re-review độc lập SP3-0 vòng 6, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 5, R6-01 · P2 · Fixture replay DR chưa khớp request và response MCP

### Community 427 - "cap_database"
Cohesion: 0.33
Nodes (4): cap_database(), test_a_transaction_sqlite_rolled_back_refuses_further_appends(), test_sqlite_full_during_a_ledger_append_is_storage_full(), test_sqlite_full_while_recording_a_policy_intent_is_storage_full()

### Community 428 - "workspace_transition_matches"
Cohesion: 0.47
Nodes (3): _is_concrete_scope(), _is_valid_digest(), workspace_transition_matches()

### Community 434 - "test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff"
Cohesion: 0.18
Nodes (3): test_r5_f6_win32_resume_rejects_higher_suspend_count_and_cutoff(), _build_k32(), _k32_hook()

### Community 436 - "5. Phân loại lỗi, redaction và quy tắc stop/cleanup"
Cohesion: 0.50
Nodes (4): 5. Phân loại lỗi, redaction và quy tắc stop/cleanup, Kiểm soát rò rỉ dữ liệu trong evidence, Mã trạng thái và stage lỗi chuẩn, Quy trình dừng và cleanup sau mỗi lần thử

### Community 437 - "Review trước triển khai · SP1 đợt 2"
Cohesion: 0.50
Nodes (4): Lượt 1, Lượt 2 và kết luận, Review trước triển khai · SP1 đợt 2, Đối chiếu phạm vi

### Community 440 - "Báo cáo re-review độc lập SP3-0 vòng 8"
Cohesion: 0.50
Nodes (4): Báo cáo re-review độc lập SP3-0 vòng 8, Kiểm tra đã chạy, Kết quả, Phạm vi

### Community 460 - ".rebuild_projections"
Cohesion: 0.16
Nodes (10): live_prefix(), rebuild_prefix(), upsert_pending_review(), _create_live_tables(), _create_tables(), _objects(), _quote(), _replay() (+2 more)

## Knowledge Gaps
- **1 isolated node(s):** `super-brain2`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 6810 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **112 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `BrainError` connect `BrainError` to `_outbox_io.py`, `load_catalog`, `GuardedReviewRunner`, `create_store_backup`, `errno`, `test_r2_02_restore_between_copies_is_never_committed_as_fresh`, `CaptureBatchCommand`, `reopen_kernel_job_runtime`, `OsAdapters`, `AuthSnapshot`, `ApplyJournal`, `test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning`, `KindRegistry`, `KernelIdempotencyStore`, `test_i4_r7_remediation.py`, `UsageRecord`, `SkillService`, `test_runtime.py`, `PhysicalObjectId`, `core/kernel.py`, `ResourceDigest`, `approvals.py`, `os_adapters`, `classify_proposal_risk`, `CallResult`, `sp4_promotion_fixtures.py`, `bootstrap_templates.py`, `verify_backup`, `CallContext`, `_skill_review_preflight.py`, `SkillRevisionView`, `inc2_native.py`, `Isolated Behavioral Mutations (`252/252` Single-Fault Mutants Verified on Code Commit `600c5ce`)`, `._locked`, `OutboxPermissionsPort`, `InstalledEnv`, `test_signer_and_layer2_authority.py`, `JobRecord`, `test_i4_vanished_entry_walk.py`, `FixtureKernelDomain`, `LineageRef`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `test_kernel_native_receipt_contract.py`, `SignerEnrollment`, `open_cloned_runtime`, `_privacy_rules.py`, `DaemonDoctorRunner`, `test_paths.py`, `test_capture_envelope_and_privacy.py`, `test_t8_review_p01_r3_spellings.py`, `_run_main`, `review_profile.py`, `PrivacyFilter`, `test_ledger.py`, `InstalledServeProcess`, `HttpFramingError`, `OwnerLoop`, `test_cas.py`, `bootstrap_templates.py`, `SkillRevisionView`, `_skill_schema.py`, `test_kernel_receipts.py`, `handoff_service.py`, `test_durable.py`, `_doctor_reader.py`, `kernel_job_service`, `reopen_kernel_job_runtime`, `test_i4_r7_leased_payload_settlement.py`, `execute`, `LineageRef`, `DeferredCallbackFuture`, `permissions.py`, `test_remediation_i2_t3_lineage.py`, `test_cas_gc.py`, `schema.py`, `Runtime`, `run_hook`, `parse_json`, `normalize_call`, `PolicySkillReviewMixin`, `_wire_handoff.py`, `KernelRecord`, `DataRoot`, `SkillRef`, `test_remediation_c01_r4_reading_leftovers.py`, `crash_cases.py`, `test_kernel_privacy.py`, `test_cli_review_continue_and_operator_proposal_continue`, `reopen_kernel_job_runtime`, `_policy_skill_review_restore.py`, `LoopbackServer`, `test_remediation_c08_r6_root_itself.py`, `test_t8_review_w01_canonical_reuse.py`, `test_reducers_reject_fenced_mismatches_on_retry_terminal_and_settled_without_mutating_rows`, `FixturePromotionStore`, `test_t8_closure_normalize.py`, `test_kernel_job_worker.py`, `PolicyView`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `daemon_entry.py`, `utc_timestamp`, `inc3_i34_crash_cases.py`, `storage/test_remediation_i2_os01.py`, `ArtifactSendAttempt`, `ApprovalMessage`, `PolicyAccountingMixin`, `worker_rules.py`, `_log_rotate.py`, `FsInfo`, `test_t8_review_w01_private_equivalence.py`, `.reconcile_skill_blocks`, `test_remediation_i2_t4a.py`, `_skill_ops.py`, `_safe_hooks`, `_policy_skills.py`, `_handoff_schema.py`, `review_input.py`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `recheck_before_send`, `test_i4_r8_doctor_integrity_settle.py`, `ContentStore`, `test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race`, `test_i3_1_review_regressions.py`, `seed_principal_and_credential`, `init_store`, `StoreKernelTx`, `create_bootstrap_proposal`, `SshSigVerifier`, `collect`, `test_outbox_r8_migration_and_limits.py`, `stdio.py`, `migrate_database`, `acquire_writer`, `init_store`, `test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals`, `Intent`, `test_remediation_c04_cas_shard_boundary.py`, `1. Summary & Changes Implemented`, `Path`, `_pinned_perm_check.py`, `digest_tree`, `_NonOwnerParentPermissions`, `ProducerCaptureGap`, `tighten_data_root_permissions`, `WindowsPublisher`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `test_remediation_c04_r8_backup_files.py`, `PolicySessionMixin`, `test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations`, `core/errors.py`, `LoopbackTransportError`, `._check`, `toml_tables.py`, `inc3_i34_crash_child.py`, `test_native_hook_config_schema.py`, `digest_bytes`, `test_sp2_daemon_leased_attempt_retry.py`, `inc2_t8_child.py`, `assert_promotion_state_unchanged`, `OwnerLoop`, `Path`, `test_t8_closure_wire.py`, `test_windows_r20_f1_f2_authority_and_sync_durability`, `test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning`, `_hook_adapter_bridge.py`, `test_i4_a1_a2_job_lifecycle.py`, `_continuity_schema.py`, `test_t8_review_p01_n01_linear.py`, `AsyncThunkNotifier`, `os/workspaces.py`, `ports/skill_review.py`, `ports/skills.py`, `map_os_error`, `_AdmittedOwnerSession`, `run_sp2_doctor_probes`, `contextlib`, `_key`, `.get_proposal`, `harness/__init__.py`, `pytest`, `.on_stage_store`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `os_adapters`, `sqlite_error`, `review_web_entry.py`, `test_t8_closure_prequeue.py`, `_wire_catalog.py`, `test_outbox_r9_ack_cursor_bounds.py`, `OsAdapters`, `test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper`, `test_doctor_snapshot_groups_and_durability_tier`, `FailingParentSync`, `_handoff_types.py`, `inc3_crash_cases.py`, `test_remediation_i2_t3_privacy.py`, `_kernel_approval.py`, `_proposal_codec.py`, `test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed`, `_skill_review_lifecycle.py`, `LedgerEntry`, `WorkspaceBinding`, `test_t8_closure_privacy_r5_paths.py`, `JsonValue`, `_is_link`, `_fail_terminal_once`, `ErrorCode`, `cap_database`, `parse_v4_page_refs`, `_require_strict_positive_int`, `.rebuild_projections`?**
  _High betweenness centrality (0.217) - this node is a cross-community bridge._
- **Are the 1002 inferred relationships involving `BrainError` (e.g. with `Đã hoàn thiện trong kernel SP1 đợt 2` and `1. Summary & Changes Implemented`) actually correct?**
  _`BrainError` has 1002 INFERRED edges - model-reasoned connections that need verification._
- **What connects `super-brain2` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `_outbox_io.py` be split into smaller, more focused modules?**
  _Cohesion score 0.035500427715996576 - nodes in this community are weakly interconnected._
- **Why does `ErrorCode` connect `ApplyJournal` to `_outbox_io.py`, `load_catalog`, `create_store_backup`, `errno`, `CaptureBatchCommand`, `reopen_kernel_job_runtime`, `OsAdapters`, `AuthSnapshot`, `KindRegistry`, `KernelIdempotencyStore`, `test_i4_r7_remediation.py`, `UsageRecord`, `test_runtime.py`, `PhysicalObjectId`, `core/kernel.py`, `ResourceDigest`, `approvals.py`, `os_adapters`, `classify_proposal_risk`, `CallResult`, `bootstrap_templates.py`, `verify_backup`, `CallContext`, `_skill_review_preflight.py`, `SkillRevisionView`, `OutboxPermissionsPort`, `InstalledEnv`, `test_signer_and_layer2_authority.py`, `JobRecord`, `test_i4_vanished_entry_walk.py`, `FixtureKernelDomain`, `LineageRef`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `SignerEnrollment`, `open_cloned_runtime`, `_privacy_rules.py`, `DaemonDoctorRunner`, `test_paths.py`, `test_capture_envelope_and_privacy.py`, `test_t8_review_p01_r3_spellings.py`, `_run_main`, `review_profile.py`, `PrivacyFilter`, `test_ledger.py`, `HttpFramingError`, `OwnerLoop`, `test_cas.py`, `bootstrap_templates.py`, `_skill_schema.py`, `test_kernel_receipts.py`, `handoff_service.py`, `test_durable.py`, `_doctor_reader.py`, `kernel_job_service`, `reopen_kernel_job_runtime`, `test_i4_r7_leased_payload_settlement.py`, `LineageRef`, `DeferredCallbackFuture`, `permissions.py`, `test_remediation_i2_t3_lineage.py`, `test_cas_gc.py`, `schema.py`, `Runtime`, `run_hook`, `parse_json`, `normalize_call`, `_wire_handoff.py`, `DataRoot`, `SkillRef`, `test_remediation_c01_r4_reading_leftovers.py`, `crash_cases.py`, `test_kernel_privacy.py`, `test_cli_review_continue_and_operator_proposal_continue`, `reopen_kernel_job_runtime`, `_policy_skill_review_restore.py`, `LoopbackServer`, `_ArbiterTestSession`, `test_remediation_c08_r6_root_itself.py`, `test_t8_review_w01_canonical_reuse.py`, `test_reducers_reject_fenced_mismatches_on_retry_terminal_and_settled_without_mutating_rows`, `test_t8_closure_normalize.py`, `test_kernel_job_worker.py`, `PolicyView`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `daemon_entry.py`, `utc_timestamp`, `inc3_i34_crash_cases.py`, `storage/test_remediation_i2_os01.py`, `ArtifactSendAttempt`, `ApprovalMessage`, `PolicyAccountingMixin`, `worker_rules.py`, `_log_rotate.py`, `FsInfo`, `test_t8_review_w01_private_equivalence.py`, `test_remediation_i2_t4a.py`, `_skill_ops.py`, `_policy_skills.py`, `_handoff_schema.py`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `test_i4_r8_doctor_integrity_settle.py`, `ContentStore`, `test_r7_verified_ssh_scratch_dir_never_exposes_inheriting_acl_window_on_race`, `test_i3_1_review_regressions.py`, `seed_principal_and_credential`, `init_store`, `StoreKernelTx`, `process_started_at_for_pid`, `create_bootstrap_proposal`, `SshSigVerifier`, `test_outbox_r8_migration_and_limits.py`, `stdio.py`, `migrate_database`, `acquire_writer`, `init_store`, `test_strict_validation_and_bounds_on_enrollments_keys_targets_and_approvals`, `Intent`, `test_remediation_c04_cas_shard_boundary.py`, `1. Summary & Changes Implemented`, `_pinned_perm_check.py`, `digest_tree`, `_NonOwnerParentPermissions`, `ProducerCaptureGap`, `tighten_data_root_permissions`, `WindowsPublisher`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `.test_shutdown_drains_with_one_grace_and_closes_transport`, `test_remediation_c04_r8_backup_files.py`, `Path`, `PolicySessionMixin`, `core/errors.py`, `LoopbackTransportError`, `toml_tables.py`, `inc3_i34_crash_child.py`, `test_native_hook_config_schema.py`, `digest_bytes`, `test_sp2_daemon_leased_attempt_retry.py`, `inc2_t8_child.py`, `assert_promotion_state_unchanged`, `OwnerLoop`, `test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards`, `Path`, `test_t8_closure_wire.py`, `test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning`, `_hook_adapter_bridge.py`, `test_i4_a1_a2_job_lifecycle.py`, `_continuity_schema.py`, `AsyncThunkNotifier`, `test_pin_checked_before_any_http`, `os/workspaces.py`, `ports/skill_review.py`, `ports/skills.py`, `map_os_error`, `contextlib`, `MockTlsServer`, `_key`, `.get_proposal`, `harness/__init__.py`, `pytest`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `os_adapters`, `sqlite_error`, `BrainError`, `review_web_entry.py`, `test_t8_closure_prequeue.py`, `_wire_catalog.py`, `test_outbox_r9_ack_cursor_bounds.py`, `OsAdapters`, `test_f4_manifest_driven_rebootstrap_preserves_u1_and_blocks_in_slice_tamper`, `test_doctor_snapshot_groups_and_durability_tier`, `FailingParentSync`, `test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access`, `_handoff_types.py`, `inc3_crash_cases.py`, `test_remediation_i2_t3_privacy.py`, `_kernel_approval.py`, `test_slow_header_exact_deadline_boundary_cases`, `_proposal_codec.py`, `test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed`, `_skill_review_lifecycle.py`, `LedgerEntry`, `WorkspaceBinding`, `test_t8_closure_privacy_r5_paths.py`, `JsonValue`, `_is_link`, `_fail_terminal_once`, `ErrorCode`, `cap_database`, `parse_v4_page_refs`, `.rebuild_projections`?**
  _High betweenness centrality (0.094) - this node is a cross-community bridge._
- **Are the 1258 inferred relationships involving `ErrorCode` (e.g. with `5. Atomic Whole-Batch Refusal Matrix` and `Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`)`) actually correct?**
  _`ErrorCode` has 1258 INFERRED edges - model-reasoned connections that need verification._
- **Should `load_catalog` be split into smaller, more focused modules?**
  _Cohesion score 0.037606837606837605 - nodes in this community are weakly interconnected._