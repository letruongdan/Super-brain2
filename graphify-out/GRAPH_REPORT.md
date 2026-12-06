# Graph Report - execute_sprint_3_plan  (2026-12-06)

## Corpus Check
- 706 files · ~1,252,643 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .lock 1)

## Summary
- 18788 nodes · 79086 edges · 408 communities (319 shown, 89 thin omitted)
- Extraction: 78% EXTRACTED · 22% INFERRED · 0% AMBIGUOUS · INFERRED: 17553 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `a8e54822`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Scope
- _outbox_seq.py
- handoff_service.py
- inc2_native_owner.py
- FakeClock
- fake_link
- KindRegistry
- test_kernel_daemon.py
- CallResult
- backup.py
- ApplyJournal
- _pinned_perm_check.py
- ApprovalMessage
- os_adapters
- test_i4_r4_remediation.py
- open_runtime
- KindRegistry
- Path
- verify_admitted_store_pair
- Migration
- _skill_usage_store.py
- test_sp2_store_v7_migration.py
- test_windows_r18_f4_executor_post_harden_and_post_move_rechecks
- ResourceDigest
- approvals.py
- os_adapters
- test_i4_owner_thread_remediation.py
- _ro_db
- BrainError
- test_layout.py
- normalize_call
- PolicyStore
- ports/skills.py
- TransportTemplate
- FakeClock
- parametrize
- JobService
- inc2_native.py
- os
- PolicyAuthorityMixin
- test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences
- test_signer_and_layer2_authority.py
- KernelRecord
- run_gate
- Path
- FixtureKernelDomain
- KernelTx
- test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent
- test_kernel_native_receipt_contract.py
- _doctor_reader.py
- test_restore.py
- privacy.py
- DaemonDoctorRunner
- ErrorCode
- JsonValue
- test_gate_receipt.py
- test_t8_review_p01_r3_spellings.py
- _hook_adapter_bridge.py
- reopen_kernel_job_runtime
- JobRecord
- test_t9_gate_job_drain.py
- PrivacyFilter
- ._open_registered
- test_capture_ack_and_crash_matrix.py
- Runtime
- OwnerLoop
- _observe_raw_file_io
- test_cas.py
- test_i4_vanished_entry_walk.py
- merger.py
- SkillRef
- CaptureDoctorProbePort
- test_kernel_receipts.py
- pytest
- test_durable.py
- application/doctor.py
- test_t8_review_w01_canonical_reuse.py
- test_sp2_5_production_wiring.py
- test_i4_r7_leased_payload_settlement.py
- StagedKernelStore
- _server_http.py
- test_i2_close_01_transport_stdio.py
- _future_notify.py
- permissions.py
- WriterLease
- test_t9_client_sighting.py
- test_owner_driver_non_release_error_quiesced_and_timeout_logging
- schema.py
- test_i2_close_01_wire_replay.py
- test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises
- BoundedJsonWorker
- Runtime
- kernel_schema.py
- test_loopback_frames.py
- test_remediation_i2_t3_lineage.py
- test_apply_backup_mode.py
- Path
- _doctor_storage_probes.py
- NativeHostReceipt
- test_capture_envelope_and_privacy.py
- Inc2ChildProcess
- .at
- harness/__init__.py
- test_kernel_privacy.py
- test_t8_closure_privacy.py
- SkillRevisionView
- _doctor_fix.py
- test_runtime.py
- test_gate_time_budget.py
- _policy_mutations.py
- Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan
- LoopbackServer
- test_remediation_c08_gate_environment.py
- _skills_delivery.py
- _policy_accounting.py
- _ArbiterTestSession
- test_remediation_c08_r6_root_itself.py
- OutboxSpool
- _drive
- _policy_layer2.py
- _policy_approvals.py
- test_t9_libproc_client_pid.py
- Path
- test_win32_job_object_lifecycle_and_non_win32_graceful_noop
- test_remediation_c02_r6_restore_marker.py
- Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native
- test_outbox_durability_and_limits.py
- PermissionGuard
- create_store_backup
- continuity/sessions.py
- contextlib
- test_i4_r8_blob_verify_transient.py
- Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2)
- test_writable_shim_observes_commit_unknown_before_release
- _policy_grants.py
- _ScandirStatEntryProxy
- digest_tree
- _AdmittedOwnerSession
- _log_rotate.py
- submit_episode
- MirrorCandidate
- test_t8_review_w01_private_equivalence.py
- _daemon_health.py
- test_remediation_i2_t4a.py
- storage/skills.py
- test_t8_closure_privacy_r2_gates.py
- Super-brain2: thiết kế hệ thống tổng thể
- test_t9_checkout_spelling.py
- test_outbox_r8_migration_and_limits.py
- PolicySkillMixin
- inc2_child.py
- .reconcile_skill_blocks
- test_remediation_c04_cas_shard_boundary.py
- test_remediation_c08_r2_real_probe.py
- test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches
- ContinuityStorePort
- crash_cases.py
- test_i4_r8_doctor_integrity_settle.py
- owner_entry.py
- make_operator_executor
- test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed
- AuthGate
- _doctor_fix_wiring.py
- bootstrap_templates.py
- _posix_dev_ino_sim
- WorkspaceBinding
- TransportHarness
- spawn
- test_reconcile_journals_r21_case93_case107_and_trust_reset
- test_bounded_worker.py
- test_outbox_r9_ack_cursor_bounds.py
- inc3_i34_crash_child.py
- FakeMonotonicClock
- ReviewWebServer
- test_owner_driver_non_release_error_quiesced_and_timeout_logging
- Path
- Kế hoạch trích xuất Super-brain2
- test_i4_a1_a2_job_lifecycle.py
- _Run
- IdGenerator
- full_fsync
- test_native_hook_config_schema.py
- inc3_crash_cases.py
- Any
- Path
- test_imports.py
- Path
- test_p2_12_periodic_schedule_dedup_backward_clock_and_restore_reset
- SkillService
- collect
- CaptureDoctorSnapshot
- _NonOwnerParentPermissions
- test_remediation_i2_t5.py
- LockHandle
- test_i2_close_01_canonical_compat.py
- test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths
- v5_ready_stage_clone
- fixture_daemon
- doctor_probes_sp2.py
- _skill_delivery_store.py
- 2026-11-26-sp3-skill-loop.md
- test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations
- _remove_gate_worktree
- serve
- open_cloned_runtime
- test_t8_closure_privacy_r2_gates.py
- SkillGetResultView
- test_kinds.py
- AsyncThunkNotifier
- test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks
- _fsync_directory
- assert_not_stored_policy_not_holder_ack_pair
- test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification
- test_faults.py
- Counter
- LineageRef
- test_tls_expiring_health_zero_request_io_while_periodic_doctor_due
- JsonValue
- test_t8_closure_normalize.py
- FakeClock
- The lenses
- The lenses
- The lenses
- _patch_doctor_enqueue_busy
- _Glob
- with
- test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards
- json_hook_groups.py
- KernelBridge
- test_t8_closure_wire.py
- _drive
- test_remediation_c04_r6_backup_container_perms.py
- Trace
- continuity_refresh_handler
- _continuity_schema.py
- physical_fs.py
- test_i4_r7_remediation.py
- gate-windows-worker
- SkillRestoreStageHook
- test_t8_closure_privacy_r5_shapes.py
- FakeProbe
- PolicySessionMixin
- SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts
- 3. Verbatim Isolated Mutation Diffs & Receipts
- durable.py
- os/workspaces.py
- test_hook_deadline_gap.py
- SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive
- store_factory
- RealPytestRunner
- make_live_layer2_lookup
- core/errors.py
- LedgerEntry
- test_remediation_c05_shard_parent_sync.py
- _FailOnSecondWriteBuffer
- test_t8_closure_privacy_r4_literals.py
- is_seq_acked_in_pages
- test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access
- host_version.py
- map_os_error
- Super-brain2 Parallel Development Implementation Plan
- Path
- steps
- ast
- architecture/test_remediation_i2_os01.py
- _ItemQueue
- test_a_retry_in_a_new_process_syncs_cas_before_the_ref
- sp2_crash_child.py
- gate-macos-aggregate
- test_job_service_persists_accounting_in_policy_db_before_brain_db_and_recovers_mid_crash
- test_t8_closure_prequeue.py
- _tls_identity.py
- ReservationPhase
- Phát hiện
- Phát hiện cần xử lý
- _policy_v4
- worker
- test_profile_requires_exact_owner_only_paths_and_types
- compute_skill_reconcile_manifest_digest
- main.py
- .at
- application/maintenance.py
- WindowsPublisher
- portability
- test_t8_closure_privacy_r3_casefold.py
- _CommandQueue
- intercept_sends
- test_any_exception_from_the_real_probe_is_a_reason
- _DeniedTaskOwnerReads
- Phát hiện
- 5. Phân loại lỗi, redaction và quy tắc stop/cleanup
- GIT_CONFIG_COUNT
- inc4_crash_child.py
- assert_not_skill_or_internal_target
- RiskLevel
- Bàn giao SP1 đợt 1: nền tảng storage
- test_finish_honors_cutoff_under_observed_join_leeway
- Review trước triển khai · SP1 đợt 2
- Báo cáo re-review độc lập SP3-0 vòng 4
- _bootstrap_wiring.py
- windows
- Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài
- test_cli_init_and_authority.py
- .transact
- retry-safe-sqlite-migration-check
- test_t8_closure_privacy_r5_paths.py
- gate-windows-aggregate
- matrix
- with
- Báo cáo re-review độc lập SP3-0 vòng 5
- test_approval_verifiers.py
- Fix Note · Review độc lập SP3-0 (F1–F6)
- Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7
- Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3
- Review vòng 5 (đóng) · Plan SP1 đợt 2
- _CountingMonotonicClock
- _transact
- gate
- gate-macos-worker
- on
- env
- scope
- on
- _decode_legacy_missing_hold
- transport_template
- Báo cáo re-review độc lập SP3-0 vòng 7
- _arm_cancel_on_delivery
- ShardRunner
- os/clock.py
- _NoPolicy
- Báo cáo re-review độc lập SP3-0 vòng 6
- Kết quả O11a qua OpenRouter
- test_lock.py
- sqlite3
- _SilentRequestParser
- AGENTS.md
- CLAUDE.md
- enqueue_job
- WorkspaceBinding
- super-brain2
- test_windows_m1_workflow_fallback_selector_behavior
- _DoctorOwnerSession
- _RetryLane
- SP3-0 · Fix note sau review toàn bộ SP3
- test_is_worktree_registered_tolerates_broken_unrelated_worktree_entries
- KernelPrivacyScanner
- test_t9_r05_win32_job_pids_cap_break_on_large_assigned_count
- serve_config_path
- Báo cáo re-review độc lập SP3-0 vòng 8
- process_started_at_for_pid
- O11c · Cửa sổ công việc Super-brain2

## God Nodes (most connected - your core abstractions)
1. `BrainError` - 2198 edges
2. `ErrorCode` - 1510 edges
3. `JsonValue` - 936 edges
4. `os_adapters()` - 799 edges
5. `OsAdapters` - 723 edges
6. `FakeClock` - 650 edges
7. `digest_bytes()` - 443 edges
8. `canonical_json()` - 354 edges
9. `seed_principal_and_credential()` - 326 edges
10. `new_id()` - 311 edges

## Surprising Connections (you probably didn't know these)
- `I3-0 · Chốt ma trận hợp đồng, reseal dependencies và bảng điểm crash` --references--> `ApplyJournal`  [INFERRED]
  docs/superpowers/plans/2026-11-18-sp1-increment3-review-apply.md → src/superbrain/core/proposals.py
- `Global Constraints` --references--> `ChangeProposal`  [INFERRED]
  docs/superpowers/plans/2026-11-18-sp1-increment3-review-apply.md → src/superbrain/core/proposals.py
- `4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4)` --references--> `OutboxSpool`  [INFERRED]
  docs/design/sp2-host-capture-matrix.md → src/superbrain/storage/outbox.py
- `3.4 Quy tắc nhóm skill, biến thể và gộp trùng (`proposed_pending_review` + `provisional_pending_o11`)` --references--> `SkillRef`  [INFERRED]
  docs/notes/2026-11-26-sp3-o11.md → src/superbrain/core/_kernel_skills.py
- `R3-03 · P2 · Ca đối nghịch ghim bản lịch sử (`epoch=1`) khi head đã tiến (`epoch=2`)` --references--> `SkillRef`  [INFERRED]
  docs/reviews/2026-11-27-sp3-0-rereview-r3-fix-note.md → src/superbrain/core/_kernel_skills.py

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
- 2-file cycle: `src/superbrain/ports/_handoff_state_types.py -> src/superbrain/ports/_handoff_types.py -> src/superbrain/ports/_handoff_state_types.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_server.py -> src/superbrain/cli_api/_loopback_server_flow.py -> src/superbrain/cli_api/_loopback_server.py`
- 2-file cycle: `src/superbrain/cli_api/_loopback_connect.py -> src/superbrain/cli_api/loopback.py -> src/superbrain/cli_api/_loopback_connect.py`
- 2-file cycle: `src/superbrain/composition/_daemon_serve_config.py -> src/superbrain/composition/daemon_entry.py -> src/superbrain/composition/_daemon_serve_config.py`
- 2-file cycle: `src/superbrain/composition/_daemon_session.py -> src/superbrain/composition/_daemon_session_work.py -> src/superbrain/composition/_daemon_session.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_ops.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/composition/_daemon_doctor.py -> src/superbrain/composition/_daemon_doctor_work.py -> src/superbrain/composition/_daemon_doctor.py`
- 2-file cycle: `src/superbrain/application/_approvals_actions.py -> src/superbrain/application/approvals.py -> src/superbrain/application/_approvals_actions.py`
- 2-file cycle: `src/superbrain/application/_owner_loop_queue.py -> src/superbrain/application/owner_loop.py -> src/superbrain/application/_owner_loop_queue.py`

## Communities (408 total, 89 thin omitted)

### Community 0 - "Scope"
Cohesion: 0.03
Nodes (108): 11-Lens Table (Whole SP2-4 Change), Defect Classes Caught & Fixed During Integration and Audit, Evidence Receipts (Outside Repo Tree), Finding B — Architecture Layer Boundaries (`ports` / `storage` vs `domain`), Finding C — Fail-Closed Store v8 Upgrade Guard (`apply_handoff_store_v8`), Request for Independent Reviewer, SP2-4 Pre-Review Note (11-Lens Self-Audit), 1. Invariant (+100 more)

### Community 1 - "_outbox_seq.py"
Cohesion: 0.05
Nodes (57): _merge_acks(), CaptureBatchAck, default_outbox_dir_renamer(), register_outbox_dir_renamer(), merge_acked_ranges(), split_contig_and_sparse(), backfill_binding_digest_if_missing(), binding_row() (+49 more)

### Community 2 - "handoff_service.py"
Cohesion: 0.05
Nodes (49): 1. Invariant, 3. Lens Table (Audited on Both Repaired and Newly Added Surface), Finding 2 (P2) — L2 `revision_history` Must Include Causal Prior Revisions Within 256 KB Budget Across Restores, SP2-4 Review Fix Note (`d65063c` -> Remediation Round 4), _render_artifact(), _render_delivery(), _discover_entries_to_dicts(), _selector_from_args() (+41 more)

### Community 3 - "inc2_native_owner.py"
Cohesion: 0.05
Nodes (61): _utc_now_z(), holder(), test_lsof_output_with_one_holder_on_two_fds_names_it(), test_lsof_output_with_two_holders_is_ambiguous(), test_proc_net_tcp_ip_matching_and_stripped_env_hygiene(), _bad_lookup(), _before(), _child_bootstrap() (+53 more)

### Community 4 - "FakeClock"
Cohesion: 0.02
Nodes (145): 2. Sibling Sweep, I7 — Missing `checkout_id` Authorization on Skill Episode & Outcome Replay/Conflict Masking, 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle, 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle, main(), run_fixture_rehearsal(), _write_bootstrap(), create_store_tls() (+137 more)

### Community 5 - "fake_link"
Cohesion: 0.12
Nodes (19): Task 3: Port `PathSafety` và adapter đường dẫn, OsPathSafety, PathSafety, test_default_data_root(), test_default_data_root_missing_variable(), test_inspection_failure_fails_closed(), lstat(), test_linked_ancestor_is_refused() (+11 more)

### Community 6 - "KindRegistry"
Cohesion: 0.07
Nodes (48): counter(), CounterProjection, append_n(), capture(), counter_in(), FailingProjection, IndexedProjection, insert_raw_ledger_row() (+40 more)

### Community 7 - "test_kernel_daemon.py"
Cohesion: 0.02
Nodes (104): 2. Sibling Sweep, Thứ tự thực hiện 6a–6b, create_daemon_owner_loop(), _factory(), DaemonTestHooks, RecoveryCounts, _act(), _bg() (+96 more)

### Community 8 - "CallResult"
Cohesion: 0.04
Nodes (20): KernelDeadlineCoordinator, SubmittedKernelRequest, _coerce_scope_key(), _deliver_settled(), enter_commit(), invoke_response_callback(), make_checked_error(), _make_response_thunk() (+12 more)

### Community 9 - "backup.py"
Cohesion: 0.06
Nodes (38): Backup, Task 15: Migration của kho và policy store, copy_blobs(), copy_database(), create_maintenance_backup(), _data_version(), _fail(), _has_table() (+30 more)

### Community 10 - "ApplyJournal"
Cohesion: 0.03
Nodes (133): ApplyJournal và recovery_grant (SP1 đợt 3, I3-3), Hợp đồng dùng chung xuyên suốt `I3-1`..`I3-5`, I3-2 · `ChangeProposal`, hợp nhất file dùng chung và publish theo `ApplyJournal`, I3-3 · Hướng phục hồi (`direction`), `recovery_grant` và ma trận điểm crash từ wheel, _is_applied_rollback_journal(), _project_missing_turns(), _record_failed_journal(), _save_recovery_marker() (+125 more)

### Community 11 - "_pinned_perm_check.py"
Cohesion: 0.24
Nodes (4): integrity_level(), integrity_level_name(), is_app_container(), _open_token()

### Community 12 - "ApprovalMessage"
Cohesion: 0.02
Nodes (114): 1.3 Kiểm kê điểm nối (seam) trên SP2-5 (`6cba78a`) và hai mở rộng cần cho SP3, I3-5 · Trang duyệt `review_web`, cài rule §7.4 và bàn giao sang Đợt 4 / SP2, merge_markdown_block(), prepare_proposal_challenge(), _validate_turn_approval(), _conflict(), _invalid(), ReviewApplyService (+106 more)

### Community 13 - "os_adapters"
Cohesion: 0.16
Nodes (31): os_adapters(), LockState, fresh_root(), slot_bytes(), test_acquire_fails_without_a_lease_when_the_epoch_cannot_be_made_durable(), test_both_slots_corrupt_is_integrity_failure(), test_bump_epoch_is_persisted(), test_corrupt_slot_beside_an_absent_slot_is_integrity_failure() (+23 more)

### Community 14 - "test_i4_r4_remediation.py"
Cohesion: 0.04
Nodes (82): _submit_tool(), _checkout(), _cli(), _deep_health(), _doctor_jobs(), _doctor_runs(), _drop_store_owner(), _Env (+74 more)

### Community 15 - "open_runtime"
Cohesion: 0.05
Nodes (61): Restore bước 7 và drain (SP1 đợt 3, I3-4), 5.1 Thứ tự phụ thuộc với SP1 Đợt 3 (`I3`), 1. Ma trận Restore đa kho & Epoch (`SP3-2`, ca §20 số 83, 84, 96), 2. Ma trận Version Fence (`SP3-2` / `SP3-6`, Review Lens #3), SP3 Restore, Version Fence & Crash Matrix (Thiết kế SP3-0), 3.2 Bảng trạng thái đầy đủ của một Skill Revision (`spec_locked` + `proposed_pending_review`), Xử lý review kế hoạch SP1 đợt 3 và SP2 · 18/11/2026, Đối chiếu 11 lens (+53 more)

### Community 16 - "KindRegistry"
Cohesion: 0.05
Nodes (56): Cách đọc bảng, Migrate, Quyết định chốt trong plan này, Task 11: Policy store, đối chiếu intent, `trust_generation` và khởi động runtime, Task 6: Khóa ghi, bố cục data root, writer lease và harness tiến trình con, check_handlers(), with_defaults(), KindRegistry (+48 more)

### Community 17 - "Path"
Cohesion: 0.08
Nodes (47): SP2-5 · Adapter Claude Code & Codex, xác minh lớp 2 (`NativeHostReceipt`) và diễn tập M1, aggregate_partition_receipts(), _assert_observed_worker_reads(), _build_r42_binding_fixture(), _create_cyclic_link_pair(), _forbidden_io_events(), _make_dir_link(), _make_worker_attempt() (+39 more)

### Community 18 - "verify_admitted_store_pair"
Cohesion: 0.07
Nodes (7): Behavioral Mutation Receipts (Bug-Proof Testing), Critical Findings, Minor #1 (`docs sync`) — Aligning SP3 Crash Matrix with SP1 `skill_activation_grants`, Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment, Minor Findings, SP3-6 Codex Round 2 Remediation — 3-Part Fix Notes & Mutation Receipts, verify_admitted_store_pair()

### Community 19 - "Migration"
Cohesion: 0.15
Nodes (25): 6.1 Original RED (observed on Round 8 test cases BEFORE Round 8 `src/` / `docs/` edits), 6.2 Final GREEN & Static Checks (after all edits and mutation restorations), 6.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), 6. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, 2. P2 (I9) — Enforce `_preflight_restore_fences` Before `issue_nonce` in `online_preview_with_challenge` (`_maintenance_adapter.py`), 6.1 Original RED (observed on Round 9 test cases BEFORE corresponding `src/` edits), 6.2 Final GREEN & Static Checks (after all fixes and mutation restorations), 6.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS) (+17 more)

### Community 20 - "_skill_usage_store.py"
Cohesion: 0.12
Nodes (12): I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`), I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills, Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`), Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission, Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay, Important Findings, SkillUsageBreakdownDTO, read_applied_skill_read_source_in_db() (+4 more)

### Community 21 - "test_sp2_store_v7_migration.py"
Cohesion: 0.07
Nodes (37): test_owner_loop_retries_a_refresh_after_the_binding_authority_reads_again(), _ingest(), _refreshed(), _still_pending(), test_owner_loop_survives_a_sqlite_failure_reading_the_task_owner_and_refreshes_after_it(), _ingest(), _Faults, _handlers() (+29 more)

### Community 22 - "test_windows_r18_f4_executor_post_harden_and_post_move_rechecks"
Cohesion: 0.02
Nodes (54): _r18_swap_same_bytes(), test_r54_rollback_post_rename_blocks_acl_and_perm_error_stays_resumable(), _fake_stat(), _flaky_acl(), _q25_deny(), test_windows_r18_f1_probe_acl_and_post_rename_revert_errors(), _acl_fail(), _acl_swap_tgt() (+46 more)

### Community 23 - "ResourceDigest"
Cohesion: 0.08
Nodes (55): digest_bytes(), ResourceDigest, is_verified_l1_send(), ReadAckInput, KernelBlobStager, clock(), _count_rows(), _desc() (+47 more)

### Community 24 - "approvals.py"
Cohesion: 0.05
Nodes (32): I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`, _commit_proposal_action(), _prepare_enroll(), _prepare_proposal_action(), _prepare_restore(), OperatorHandle, OperatorService, _checked_on_owner() (+24 more)

### Community 25 - "os_adapters"
Cohesion: 0.03
Nodes (77): _enospc(), test_directory_sync_on_a_full_disk_is_storage_full(), test_metadata_writes_on_a_full_disk_are_storage_full(), _full_for(), _ack(), _bucket_keys(), _enqueue_hook(), _has_v4_artifact() (+69 more)

### Community 26 - "test_i4_owner_thread_remediation.py"
Cohesion: 0.06
Nodes (50): _BlockingPermissions, _doctor_job_states(), _f3_setup(), _is_under(), _post_operator(), _r9_abort_tcp(), _r9_faulty_server(), _r9_read_http_request() (+42 more)

### Community 27 - "_ro_db"
Cohesion: 0.06
Nodes (26): _ro_db(), _assert_no_stale_marker_in_store(), _blob_bytes_for_digest(), _job_tuple(), _spy_owner_pokes(), test_p2_10_idle_periodic_schedule_uses_single_wait_without_fast_poll_or_timers(), test_p2_11_idle_periodic_retry_cadence_and_debounced_gc(), _busy_periodic() (+18 more)

### Community 28 - "BrainError"
Cohesion: 0.02
Nodes (151): C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads, Task 1 · Schema canonical, codec và catalog, _fast_abs_str(), is_link(), _is_link(), _is_link_str(), _required(), _decode_summary_and_sources() (+143 more)

### Community 29 - "test_layout.py"
Cohesion: 0.07
Nodes (27): existing_root(), loosen(), make_entry(), make_owner_only_file(), SpyGuard, SyncSpy, test_created_directories_do_not_keep_inherited_takeover_aces(), test_data_root_paths() (+19 more)

### Community 30 - "normalize_call"
Cohesion: 0.14
Nodes (42): Task 4 · Dispatch, idempotency và deadline state machine, Thứ tự thực hiện 4a–4c, normalize_call(), _auth_for(), _count_rows(), _ctx_for(), _desc(), _expect_err() (+34 more)

### Community 31 - "PolicyStore"
Cohesion: 0.03
Nodes (82): 3. Lens Table (Audited on Both Repaired and Newly Added Surface), classify_policy_change_risk(), policy_change_subject_id(), Intent, IntentKind, create_policy_backup(), create_store_backup(), _decode_intent() (+74 more)

### Community 32 - "ports/skills.py"
Cohesion: 0.04
Nodes (39): 3.9 Kiểm soát DTO có cấu trúc ở tầng `application/` (lót đường Dashboard chỉ-đọc), I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions, M3 — `validate_skill_patch` no-op contentless patches & closure size check, 5. P3 (M1) — Base64 Trailing Newline Rejection in `schemas/mcp-tools-v2.json`, 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`), SP3-1 · Khóa wire v2 và mô hình miền, _apply(), _resource_bytes_tuples() (+31 more)

### Community 33 - "TransportTemplate"
Cohesion: 0.08
Nodes (33): _artifact(), _binding(), _call_idempotent_with_uncertain_retry(), _canary_evidence(), CapturedMcpSession, _error(), _evidence(), _external_connections() (+25 more)

### Community 34 - "FakeClock"
Cohesion: 0.05
Nodes (61): ContinuityWorkerCoordinator, _session_store_factory(), SessionStore, _cells_containing(), _create_loop_cfg(), _ev(), _open_rt(), _record_sentinel_events() (+53 more)

### Community 35 - "parametrize"
Cohesion: 0.01
Nodes (52): _install_acl_write_spies_r30(), test_r22_03_select_staging_dir_zero_side_effects_on_wrong_volume(), _spy_mkdir(), test_r23_03_ensure_trusted_dir_rejects_mount_swap_before_and_during_hardening(), _stat_spy(), test_r24_02_secure_directory_pins_handle_identity_before_acl_write(), _spy_chmod(), _spy_fchmod() (+44 more)

### Community 36 - "JobService"
Cohesion: 0.03
Nodes (40): Bản đồ file và phụ thuộc, Phạm vi và handoff, Review Focus, SP1 đợt 2 · Daemon, MCP và kernel jobs — Implementation Plan, T0 · Spike native trước khi chốt transport và schema, Task 5 · Durable jobs và recovery, Task 9 · Native connection và bàn giao đợt 2, Ánh xạ §20 và điều kiện đóng (+32 more)

### Community 37 - "inc2_native.py"
Cohesion: 0.12
Nodes (43): test_t9_r03_strict_owner_parsers_and_terminal_facts_consistency(), _check_physical_path(), EvidenceIndex, _is_link_or_reparse(), _load_verified_artifacts(), _opt_port(), _opt_pos_int(), _opt_str() (+35 more)

### Community 38 - "os"
Cohesion: 0.04
Nodes (72): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding SP2-1D20C1C-P2 (P2): Bỏ Qua Kiểm Tra Quyền Thư Mục Đích Xuất Hiện Sau `_scan_outbox` (`outbox.py:428-436`), Finding V4 & W1 (P1): `hook_entry.py` Atomic Append & Bug-Proof Testing, Optimization phụ trợ cho `SP2-V10-03` (`outbox.py`), Tóm Tắt Khắc Phục V1–V5 và W1–W4, probe_outbox_readonly() (+64 more)

### Community 40 - "test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"
Cohesion: 0.04
Nodes (64): 2. R10-02 · P2 (R9-03) — Case A Full Quarantined Subtree, Junction Classification, Broken Symlink & Isolated Nested-Lock Oracles (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits), 3.2 Final GREEN & Static Checks (strictly after final edit `_kernel_skills.py` & restorations), 3.3 4 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically on its target assertion, restored & re-verified PASS), 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts, SP3-6 Codex Round 10 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts, 2. R11-02 · P2 (R9-03) — Root Entry-Type Snapshot, `_UnreadableTarget`, & Non-Mount Reparse Classification (`tests/storage/test_sp3_skill_restore.py`), 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits) (+56 more)

### Community 41 - "test_signer_and_layer2_authority.py"
Cohesion: 0.17
Nodes (24): Review Focus, Ctx, _expect(), _intent_count(), _issue(), _KilledBetweenWrites, _message(), _open_grant() (+16 more)

### Community 42 - "KernelRecord"
Cohesion: 0.06
Nodes (27): cancel_batch(), lease(), prune(), start(), _lease_meta(), _row_fence(), complete(), reserve() (+19 more)

### Community 43 - "run_gate"
Cohesion: 0.04
Nodes (61): _aggregate_main(), _check_suite_attrs(), _ConfinedDir, default_pytest_shards(), _Evidence, EvidenceDirError, _GateIoStatusBlock, _GateIoStatusUnion (+53 more)

### Community 44 - "Path"
Cohesion: 0.06
Nodes (53): ensure_no_links_in_tree(), tighten_data_root_permissions(), _grant_wide_access(), _make_dir_link(), _adapters_with_scratch_base(), _clean_subtree(), _make_wide_dir(), _patch_scandir_entry_stat() (+45 more)

### Community 45 - "FixtureKernelDomain"
Cohesion: 0.08
Nodes (42): _arbiter_test_config(), clock(), _count_rows(), _desc(), _expect_err(), _expect_ok(), FakeMonotonicClock, _open_fixture_runtime() (+34 more)

### Community 46 - "KernelTx"
Cohesion: 0.03
Nodes (61): Finding mới, Finding A — Task Scope Resolution on C5 ReadAck (`record_projected_read_acks`), 1. Invariant, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 2 (P2) — Resume `exposure_evidence` Stratification (`read_ack` / `served_only` / `unknown`) and Receipt Binding, F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7), Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution, Important #9 (I11) — `context_budget_tokens` Enforcement on Replay Renders (+53 more)

### Community 47 - "test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent"
Cohesion: 0.14
Nodes (26): _CountingStore, _entries(), _expect(), _fail_retry(), _holds(), _invocation(), _job_row(), _lease() (+18 more)

### Community 48 - "test_kernel_native_receipt_contract.py"
Cohesion: 0.05
Nodes (66): 1. Quy tắc xin phép D8 trước khi chạm host thật, 2. Bảng Q4 · Tách biệt kết quả lịch sử T0 và verdict Task 9, 3. Quy trình chuẩn bị môi trường owner và preflight trước probe, 4. Các bước chạy kiểm chứng trên từng host được duyệt (D2 + D3), Checklist kiểm chứng kết nối native · SP1 đợt 2 (Task 9), D · T9 chuẩn bị fixture, native sau gate T8, _build_wheel_probe_and_obs(), _encode_jsonl() (+58 more)

### Community 49 - "_doctor_reader.py"
Cohesion: 0.08
Nodes (25): run_doctor(), DoctorAccountingLock, DoctorBootstrapDrift, DoctorDaemonStats, DoctorJournalInfo, DoctorLayer2HarnessStatus, DoctorPendingTombstones, DoctorProposalSummary (+17 more)

### Community 50 - "test_restore.py"
Cohesion: 0.07
Nodes (62): Policy và kho, Restore kho, Restore policy, applied_intents(), count_entries(), hold(), seed_event(), test_crash_after_store_apply_does_not_duplicate() (+54 more)

### Community 51 - "privacy.py"
Cohesion: 0.04
Nodes (37): _compile_policy(), _CompiledPolicy, _count_elements(), _entropy(), _entropy_weights(), _entropy_weights_table(), _exact_json_bytes(), _high_entropy() (+29 more)

### Community 52 - "DaemonDoctorRunner"
Cohesion: 0.04
Nodes (10): DaemonDoctorRunner, _due(), rebind_after_restore(), wait_report(), _PendingSettle, _claim_and_launch_worker(), _complete_and_publish(), _run_maintenance_and_schedule() (+2 more)

### Community 53 - "ErrorCode"
Cohesion: 0.02
Nodes (128): Global Constraints, Task 7 · CLI và MCP stdio shim, _unauthenticated(), _discard_stage(), _missing_error(), publish_new_owner_file(), _read_checked_file_bytes(), read_client_ca() (+120 more)

### Community 54 - "JsonValue"
Cohesion: 0.01
Nodes (126): M2 — `ReadAckInput` rejects explicit JSON `"artifact_kind": null` inconsistency, _digest_field(), extract_recipient_profile(), CaptureIngestService, parse_capture_batch_ack(), _parse_resume_ref(), _parse_seen_refs(), extract_projected_read_acks() (+118 more)

### Community 55 - "test_gate_receipt.py"
Cohesion: 0.04
Nodes (74): Fix note · `SP2-958A683-P2` (Loại bỏ prefilter substring thô trước `ast.parse` ở các oracle kiểm tra AST), build_receipt(), _estimated_file_cost_ms(), InterpreterInfo, parse_collected(), partition_files(), PhaseResult, shard_files() (+66 more)

### Community 56 - "test_t8_review_p01_r3_spellings.py"
Cohesion: 0.05
Nodes (62): _corpus(), _filter(), _long_hit(), _long_miss(), _policy(), _short_twin(), test_n01_n1_64_kib_text_of_many_wrapped_tokens_is_fast(), test_n01_n1_long_fixtures_are_on_the_right_side_of_the_reference() (+54 more)

### Community 57 - "_hook_adapter_bridge.py"
Cohesion: 0.18
Nodes (11): AdapterCaptureStatus, adapt_native_hook_payload(), _compute_dedup_key(), _extract_native_payload(), _extract_raw_session_id(), prepare_native_hook(), _build(), PreparedNativeHook (+3 more)

### Community 58 - "reopen_kernel_job_runtime"
Cohesion: 0.02
Nodes (113): Layer2State, _base_utc_now(), _init_doctor_root(), _post_tls(), _restore_msg(), _ssh_sig_b64(), test_90d_ttl_and_24h_debounced_gc_removes_doctor_run_and_idempotency_preserving_job_descriptor(), test_get_health_deep_quarantined_descriptor_and_blob_fail_closed_on_replay() (+105 more)

### Community 59 - "JobRecord"
Cohesion: 0.06
Nodes (14): InvocationRecord, JobRecord, PolicyAccountingPort, _bounded(), _decoded(), _epoch(), _invocation(), _job() (+6 more)

### Community 60 - "test_t9_gate_job_drain.py"
Cohesion: 0.12
Nodes (16): _win32_close_job(), ApiCall, JobOs, test_already_gone_process_is_not_an_unknown_live_process(), test_empty_job_closes_without_process_waits(), test_handle_close_failure_still_attempts_all_owned_handles_then_refuses(), test_invalid_or_duplicate_process_identity_never_opens_a_handle(), test_job_close_observes_all_processes_beyond_one_win32_wait_group() (+8 more)

### Community 61 - "PrivacyFilter"
Cohesion: 0.06
Nodes (48): 1. Invariant, 3. Lens Table (Audited on Both Repaired and New Surface), Finding 2 (P1) — `prepare_task` Privacy Filtering on `description` Before Goal Blob Staging, _low_entropy_opaque_id(), PrivacyFilter, project_manual_submission(), apply_skill_privacy_op(), FilterPolicy (+40 more)

### Community 62 - "._open_registered"
Cohesion: 0.07
Nodes (23): Bàn giao đợt 1, File Structure, Manifest trích xuất, Phạm vi của đợt 1, Review Focus, SP1 · Đợt 1: Nền lưu trữ — Implementation Plan, Task 10: GC của CAS, Task 16: Bảng điểm crash (+15 more)

### Community 63 - "test_capture_ack_and_crash_matrix.py"
Cohesion: 0.06
Nodes (38): _ev_dict(), _get_health(), _iso(), _open_persisted_loopback_transport(), _owner(), _publish_auth_overlay(), _setup_capture_and_cli(), _act() (+30 more)

### Community 64 - "Runtime"
Cohesion: 0.10
Nodes (30): Runtime, _build_event(), _build_policy_restore(), _build_quarantined_event(), _build_restore(), _build_runtime(), capture(), check_epoch() (+22 more)

### Community 65 - "OwnerLoop"
Cohesion: 0.05
Nodes (15): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding Reseal-P2 (P2): Oracle Cutoff Chung Cho Shutdown Daemon (`test_kernel_daemon.py:5223`), DeferredCallbackFuture, _error_reply_future(), OwnerLoop, expire() (+7 more)

### Community 66 - "_observe_raw_file_io"
Cohesion: 0.04
Nodes (58): _all_pin_probes_blocked(), _fd_final_path(), _is_confined_posix_leaf_open(), _observe_raw_file_io(), _audit_cb(), _maybe_wrap_stream(), __next__(), peek() (+50 more)

### Community 67 - "test_cas.py"
Cohesion: 0.04
Nodes (81): CAS, Hai điều ghi rõ, C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass, Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification, Task 12: Retention và tombstone, GcReport, _as_int(), _corrupt() (+73 more)

### Community 68 - "test_i4_vanished_entry_walk.py"
Cohesion: 0.08
Nodes (36): _clean_tree(), _deny(), _DenyLstat, _matches(), _not_found_then_deny_lookup(), _patch_get_security(), wrapper(), _patch_scandir() (+28 more)

### Community 69 - "merger.py"
Cohesion: 0.09
Nodes (30): check_clean_text(), digest_json_value(), invalid_config(), revision_conflict(), merge_json_slices(), remove_json_slices(), _set_key_path(), verify_legacy_slice() (+22 more)

### Community 70 - "SkillRef"
Cohesion: 0.04
Nodes (23): Kỹ năng, kiểm duyệt và kích hoạt (`SP3-3`), Cập nhật tham chiếu SP2-5, Fix Note · Re-review SP3-0 Vòng 2 (R2-01..R2-05), R2-02 · P2 · Đọc lại revision còn tồn tại trong snapshot theo `revision_epoch` lúc commit, R2-03 · P2 · Oracle O5 chỉ dùng lesson `active` và tính ngân sách theo payload L0 thực tế, R2-04 · P1 · Phục hồi `skill_activate` kiểm quyền hiện hành và phân biệt đã commit, R2-05 · P2 · Pin trong fixture dùng `SkillRef` đầy đủ kèm ca khác epoch, Important #2 (I1/I2) — Unified Repo Policy Enforcement Across Online Activation and Recovery (+15 more)

### Community 71 - "CaptureDoctorProbePort"
Cohesion: 0.08
Nodes (17): 1. Điểm vào, 3. Phạm vi và giới hạn, 4. Bằng chứng, Bàn giao I4 → SP2-5 · Năm mặt kiểm M1, run_external_fix_ports(), CaptureDoctorProbePort, OutboxReplayPort, OutboxReplayResult (+9 more)

### Community 72 - "test_kernel_receipts.py"
Cohesion: 0.12
Nodes (33): Task 8 · Fault injection và full gate, ack(), artifact_args(), attempt_binding(), attempts(), call(), code(), digest_pairs() (+25 more)

### Community 73 - "pytest"
Cohesion: 0.02
Nodes (107): digest(), main(), pin(), _default_windows_scratch_base(), _find_in_abs_dirs(), platform_traits(), system_temp_dir(), _system_temp_dir() (+99 more)

### Community 74 - "test_durable.py"
Cohesion: 0.09
Nodes (38): DurabilityTier, DurablePublisher, assert_io_error(), publisher_with(), raising(), test_detect_fs_never_raises_for_missing_path(), test_detect_fs_reports_this_machine(), test_disk_full_maps_to_storage_full() (+30 more)

### Community 75 - "application/doctor.py"
Cohesion: 0.11
Nodes (18): _as_list(), check_daemon(), check_harness_and_subsystems(), check_identity(), check_permissions_privacy_retention(), CheckBuilder, clip_report_str(), DoctorCheckItem (+10 more)

### Community 76 - "test_t8_review_w01_canonical_reuse.py"
Cohesion: 0.08
Nodes (22): DedicatedOwnerHarness, test_commit_continues_after_unknown_response(), _hook(), test_deadline_racing_enter_commit_has_one_response(), test_duplicate_responds_while_owner_commit_is_blocked(), test_prequeue_auth_and_hmac_do_not_call_policy_store_while_owner_is_blocked(), _active_key(), _args() (+14 more)

### Community 77 - "test_sp2_5_production_wiring.py"
Cohesion: 0.03
Nodes (88): Task 6 · Daemon và loopback admission, compute_harness_config_digest(), read_daemon_config(), reconcile_harness_layer2_in_policy(), _matching_checkouts(), _safe_opaque_version(), verify_live_layer2_harness(), os_() (+80 more)

### Community 78 - "test_i4_r7_leased_payload_settlement.py"
Cohesion: 0.15
Nodes (15): _break_payload(), _doctor_payload(), _durable(), _failing_blob_open(), _lease_and_resolve(), _row(), _seed(), test_r7_01_control_missing_or_corrupt_blob_keeps_integrity_failure_contract() (+7 more)

### Community 79 - "StagedKernelStore"
Cohesion: 0.04
Nodes (32): enqueue(), StagedKernelStore, _read(), _count_claimed_reconciles(), _enqueue_offline_doctor_job(), _transact(), _on_append(), _transact() (+24 more)

### Community 80 - "_server_http.py"
Cohesion: 0.07
Nodes (30): FramedReader, _has_forbidden_ctl(), HttpFramingError, _remaining_seconds(), RequestHead, ResponseHead, _validate_framed_headers(), _validate_header_line() (+22 more)

### Community 81 - "test_i2_close_01_transport_stdio.py"
Cohesion: 0.12
Nodes (17): _envelope_at_bytes(), _expect_error_code(), _expect_ok_prepare(), _fill_pad_to_bytes(), _mcp_result_at_bytes(), render_frame(), _NearCapResponseDomain, _pre_r41_hmac() (+9 more)

### Community 82 - "_future_notify.py"
Cohesion: 0.12
Nodes (13): collect_deferred_callbacks(), _invoke_user_cb(), is_collecting_deferred_callbacks(), _make_future_cbs_thunk(), _run(), noop_thunk(), safe_cancel(), safe_set_exception() (+5 more)

### Community 83 - "permissions.py"
Cohesion: 0.07
Nodes (25): _permission_guard(), _allowed_aces(), _ancestors(), _collect_problems(), _current_user_sid(), _decode_allowed_aces(), _inspect_error(), _is_reparse_or_link() (+17 more)

### Community 84 - "WriterLease"
Cohesion: 0.06
Nodes (56): 3. Danh mục Crashpoint thực thi SP3-2 / SP3-3 (đồng bộ `docs/design/sp1-crash-table.md`), 5. P3 (I9) — Align `sp3-restore-and-crash-matrix.md:49` with `sp1-crash-table.md:214` on `READY` Creation Timing (`sp3-restore-and-crash-matrix.md`), Task 14: Hoán đổi, phục hồi dưới lease, restore kho và restore policy, DataRoot, _check_lease(), _check_lease(), _check_lease(), _aside() (+48 more)

### Community 85 - "test_t9_client_sighting.py"
Cohesion: 0.08
Nodes (40): _closure_fn(), _conn_state(), hooks(), _make_fake_iphlpapi(), _make_fake_proc(), _next_tick(), _patch_libproc_cdll(), _safe_identity_hooks() (+32 more)

### Community 86 - "test_owner_driver_non_release_error_quiesced_and_timeout_logging"
Cohesion: 0.04
Nodes (25): 2. Sibling sweep, Kết quả gate `final-remediate-gate-v9` trên `e9bb521ef` (`--shards 6`, cache wheel lạnh):, _arm_premove_io_error(), _probe_fail_premove(), _hold_lookup_before_reply(), _event_for(), _held_best_effort(), _held_release() (+17 more)

### Community 87 - "schema.py"
Cohesion: 0.13
Nodes (36): initialize(), connect(), checkpoint_and_remove_wal(), make_db_with_meta(), pragma(), read_unchanged(), snapshot(), test_connect_rejects_when_wal_does_not_take_effect() (+28 more)

### Community 88 - "test_i2_close_01_wire_replay.py"
Cohesion: 0.12
Nodes (26): _admit_q(), _assert_replay_and_conflicts(), _assert_size_cap_rejected(), _call_at_bytes(), _ctx(), _envelope_at_bytes(), _EpisodeReplayDomain, _expect_conflict() (+18 more)

### Community 89 - "test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises"
Cohesion: 0.06
Nodes (61): build_perf_receipt(), build_privacy_corpus_sample(), build_unclosed_private_tail_sample(), build_wire_privacy_sample(), _corpus(), evaluate_cold_client_probe(), evaluate_privacy_probe(), evaluate_warm_prepare_probe() (+53 more)

### Community 90 - "BoundedJsonWorker"
Cohesion: 0.09
Nodes (5): BoundedJsonWorker, _terminate(), WorkerFailure, _Probe, _spawn()

### Community 91 - "Runtime"
Cohesion: 0.16
Nodes (45): Task 3 · Workspace identity, privacy và lineage, resolve_binding(), WorkspaceSelector, StoreWorkspaceMirror, _AmbiguousPolicy, dan(), _desc(), _entries() (+37 more)

### Community 92 - "kernel_schema.py"
Cohesion: 0.07
Nodes (27): _policy_v10(), _policy_v3(), _policy_v5(), _policy_v6(), _policy_v7(), _policy_v8(), _policy_v9(), _store_v10() (+19 more)

### Community 93 - "test_loopback_frames.py"
Cohesion: 0.08
Nodes (12): FakeClock, feed_frame(), socket_pair(), test_loopback_server_and_client_keep_separate_handshake_connect_budgets(), test_loopback_server_handshake_timeout_keeps_earlier_stop_cutoff(), test_loopback_server_handshake_timeout_uses_one_second_absolute_cap(), test_malformed_http_corpus_is_refused(), test_slow_header_and_body_share_absolute_deadline() (+4 more)

### Community 94 - "test_remediation_i2_t3_lineage.py"
Cohesion: 0.11
Nodes (48): I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub, register_snapshot(), LineageRef, binding_lineage_ref(), field_path_digest(), KernelWorkspaceStore, StoreSourceRestrictions, partial() (+40 more)

### Community 95 - "test_apply_backup_mode.py"
Cohesion: 0.02
Nodes (248): merge_json_keys(), SharedConfigMergerAdapter, reconcile_and_classify_journals(), RecoveryReport, TargetWriteInput, RiskResource, decode_journal(), encode_journal() (+240 more)

### Community 96 - "Path"
Cohesion: 0.11
Nodes (23): _assert_traced_durability_pragmas(), _build_uncheckpointed_wal_root(), reset_wal_without_shm(), _find_snapshot_connection(), _install_sqlite_tracer(), tracing_connect(), _make_probe_apply(), _make_traits() (+15 more)

### Community 97 - "_doctor_storage_probes.py"
Cohesion: 0.09
Nodes (20): describe_exception(), DoctorIdentityStats, DoctorJevStats, DoctorRetentionStats, DoctorStorageStats, PrivacyScanFinding, probe_daemon_state(), probe_identity_and_jev() (+12 more)

### Community 98 - "NativeHostReceipt"
Cohesion: 0.07
Nodes (29): 1.1 Phiên bản & bằng chứng quan sát được (read-only), 1.2 Ma trận trường quan sát O2/O9 theo từng loại dữ liệu (`unknown` / `unavailable` fail-closed), 1. Bảng nền host đã xác minh & Ma trận Capture O2/O9 (`Claude Code` & `Codex`), 3.1 Danh mục nhóm lệnh Authority bắt buộc cấu hình `ask` ở Lớp 2 (§11.3 & I3 plan), 3.2 Neo `NativeHostReceipt` & Quy tắc vô hiệu hóa kép, 3. Lớp 2 (§11.3), 11 nhóm lệnh Authority & Vô hiệu hóa `NativeHostReceipt`, 4.1 Quy tắc ACK tách riêng `Event` và `CaptureGap` khi stream outbox có lỗ sequence (`SP2-2`, §7.1 / §5.4), 4.2 Tách mốc rời `active` và mốc tạo checkpoint `in_progress_unknown` (`SP2-3`/`SP2-4`, §7.3–§7.4) (+21 more)

### Community 99 - "test_capture_envelope_and_privacy.py"
Cohesion: 0.03
Nodes (70): 1. Fix Notes Đầy Đủ Theo 11 Thấu Kính (`skills/review-lens/SKILL.md`), 1. Invariant, 1. Invariant, 2. Kết Quả Cân Chỉnh Task 5 (`scripts/gate.py` `_HEAVY_FILE_COST_MS`), 2. Sibling sweep, 3. Đối Chiếu T01–T50 và Bảng Nghiệm Thu A1–A7 (Số Liệu Thật `claude-r11-diag` -> `diag-remediate-v11`), 4. Kết Quả Gate Đã Đo Trên `5ee4f35` Và Bước Nghiệm Thu Sau Vá W3, Báo Cáo Khắc Phục Kiểm Tra Độc Lập & Đo Lường Thực Tế (`remediate-runtime-opt`) (+62 more)

### Community 100 - "Inc2ChildProcess"
Cohesion: 0.07
Nodes (12): popen(), test_t9_r05_inc2_child_suspended_spawn_and_early_launcher_exit_cleanup(), ChildOutcome, Inc2ChildProcess, test_installed_serve_process_wait_ready_requires_tls_handshake_acceptance(), test_posix_cleanup_cannot_signal_unowned_inner_process(), test_posix_cleanup_verifies_its_direct_child(), test_win32_failed_child_setup_releases_owned_resources() (+4 more)

### Community 101 - ".at"
Cohesion: 0.10
Nodes (32): a_link_named_like_a_leftover_is_not_followed(), assert_normal_data_intact(), database(), kill_a_reader(), leftovers(), make_directory_link(), seeded_root(), test_a_junction_named_like_a_reader_leftover_is_not_followed() (+24 more)

### Community 102 - "harness/__init__.py"
Cohesion: 0.09
Nodes (17): _codex_rule_file_digests(), compute_checkout_config_digest(), _json_loads_mapping(), ClaudeCodeCaptureAdapter, CodexCaptureAdapter, adapt_harness_event(), AdaptedCaptureEvent, HarnessCaptureContext (+9 more)

### Community 103 - "test_kernel_privacy.py"
Cohesion: 0.08
Nodes (45): _apply(), _assert_no_canary(), _assert_safe_error(), _StepClock, test_acronym_and_digit_word_boundaries_split_sensitive_keys(), test_adversarial_inputs_stay_within_local_budget(), test_aws_access_key_id_is_redacted(), test_benign_keys_survive_word_boundary_splits() (+37 more)

### Community 104 - "test_t8_closure_privacy.py"
Cohesion: 0.09
Nodes (40): _boundary_us(), _check_near_misses(), _check_patterns_redacted(), _components(), _concrete_component(), _corpus(), _entropy_failures(), _filtered() (+32 more)

### Community 105 - "SkillRevisionView"
Cohesion: 0.12
Nodes (12): skill_proposal_json(), _expected_activation_digests(), _is_project_repo_policy_active(), _validate_skill_activation_approval(), _delivery_eligibility_reason(), _resolve_read_status(), _rev_quarantined(), _rev_revoked() (+4 more)

### Community 106 - "_doctor_fix.py"
Cohesion: 0.08
Nodes (15): _assert_expected_entry_type(), execute_post_open_fixes(), FixInterrupted, _is_link(), make_action_outcome(), _resolve_pre_identity(), _scandir_below_root(), _verify_and_secure() (+7 more)

### Community 107 - "test_runtime.py"
Cohesion: 0.15
Nodes (24): assert_refused_before_creating(), lose_the_data_store(), raising(), test_close_is_ordered_and_idempotent(), spy(), close(), test_failed_close_keeps_the_writer_lock(), test_failed_open_releases_lease() (+16 more)

### Community 108 - "test_gate_time_budget.py"
Cohesion: 0.13
Nodes (16): clean_environment(), _cli(), _drive(), _Reached, _slow_steps(), test_cli_default_budget_is_300(), test_cli_refuses_invalid_budget_before_any_work(), test_cli_time_budget_is_passed_to_run_gate() (+8 more)

### Community 109 - "_policy_mutations.py"
Cohesion: 0.20
Nodes (23): is_trusted_bootstrap_issuer(), validate_policy_intent_payload(), build_policy_snapshot(), decode_stored_principal(), ensure_v2_tables(), _parse_policy_version(), policy_allows(), read_policy_request_digest_key() (+15 more)

### Community 110 - "Tối ưu thời gian toàn bộ bộ test để gate Windows đạt dưới 275 s — Implementation Plan"
Cohesion: 0.06
Nodes (34): Findings, Kiểm tra độc lập: tối ưu thời gian bộ test (`e4f4163..5f73a0a`), Kết quả đo lại từ receipt, Phần đạt, Chưa kiểm, Findings mới, Kiểm tra độc lập lượt 2: tối ưu thời gian bộ test (nhánh `remediate-runtime-opt`, `6dc6311`), Số đo đã đối chiếu (+26 more)

### Community 111 - "LoopbackServer"
Cohesion: 0.09
Nodes (10): 3. Lens table, _abandon_reply_future(), _accept_loop(), _conn_worker(), _handle_capture_batch(), _reject_non_mcp_tool_token(), _release_conn(), _release_owner_reply() (+2 more)

### Community 112 - "test_remediation_c08_gate_environment.py"
Cohesion: 0.11
Nodes (29): acceptance_paths(), assess_environment(), collect_environment(), default_data_root(), facts(), gate_with_environment(), GreenRunner, host_env() (+21 more)

### Community 113 - "_skills_delivery.py"
Cohesion: 0.06
Nodes (34): C2 — Marking superseded heads `dormant` breaks pinned historical revisions, C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths, I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage, I5 — Selection vs Delivery & Commit Eligibility Divergence, _has_active_project_fork(), _no_longer_eligible_get_artifact(), nominate_skills_for_work_task(), prepare_skill_get_artifact() (+26 more)

### Community 114 - "_policy_accounting.py"
Cohesion: 0.08
Nodes (19): accounting_status_of(), AccountingStatus, InvocationState, require_decimal(), _accounting_state(), accounting_schema_ready(), AccountingInvocationRecord, AccountingLockRecord (+11 more)

### Community 116 - "test_remediation_c08_r6_root_itself.py"
Cohesion: 0.15
Nodes (23): test_a_trusted_shared_root_below_a_linked_ancestor_remains_accepted(), test_an_absent_root_below_a_regular_file_is_not_accepted(), test_an_ordinary_vietnamese_space_path_remains_accepted(), test_forbidden_windows_raw_syntax_is_not_admitted(), environment_of(), grant(), path_entry(), reasons_naming() (+15 more)

### Community 117 - "OutboxSpool"
Cohesion: 0.05
Nodes (30): default_outbox_file_lock(), default_outbox_permissions(), OutboxFileLockPort, fallback_gap_id(), enqueue_fallback_gap(), prepare_outbox_frame_bytes(), stream_dir_key(), OutboxSpool (+22 more)

### Community 118 - "_drive"
Cohesion: 0.07
Nodes (21): _assert_no_ok_sample_with_foreign_span(), _Clock, _drive(), _foreign(), _full(), _Harness, _run_on(), test_r5_failed_response_never_yields_an_ok_sample_under_overlap() (+13 more)

### Community 119 - "_policy_layer2.py"
Cohesion: 0.13
Nodes (17): _integrity(), record_intent_row(), configured_layer2_checkouts(), end_recovery_grant(), _invalid(), layer2_stale_through_seq(), mark_restored_layer2_stale(), open_recovery_grant() (+9 more)

### Community 120 - "_policy_approvals.py"
Cohesion: 0.16
Nodes (17): active_signers(), _check_signer(), consume_approval(), _decode_signer(), enroll_first_signer(), enroll_signer(), _fence_trust_generation(), _insert_signer() (+9 more)

### Community 121 - "test_t9_libproc_client_pid.py"
Cohesion: 0.10
Nodes (22): _client(), _fake_proc(), readlink(), _FakeLibproc, _fdinfo(), _lookup(), _lsof(), _on() (+14 more)

### Community 122 - "Path"
Cohesion: 0.10
Nodes (35): assert_refused_attempt(), cli_or_fail(), ClockRunner, gate_cli(), gate_run(), load_attempt(), test_attempt_evidence_records_every_step_source_host_and_outcomes(), test_cli_rejects_a_zero_shard_count_before_starting_the_gate() (+27 more)

### Community 123 - "test_win32_job_object_lifecycle_and_non_win32_graceful_noop"
Cohesion: 0.06
Nodes (20): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding W3 & Rereview P2 (P2): Oracle Kill Tiến Trình, Job Object & Process Group (`test_gate_receipt.py`), _kill_tree(), _ProcessCleanupError, run(), _win32_assign_job() (+12 more)

### Community 124 - "test_remediation_c02_r6_restore_marker.py"
Cohesion: 0.21
Nodes (16): assert_refused_without_replacement(), early_policy_backup(), lose_brain_db(), marker(), publish_with_a_ledger_only_entry(), restore(), store_db_files(), test_a_crashed_policy_restore_keeps_the_signal() (+8 more)

### Community 125 - "Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native"
Cohesion: 0.22
Nodes (9): 1. Phạm vi SP1 đợt 2 và phần chuyển giao, 2. Cơ chế pin source, khác biệt spec và provenance artifact, 3. Baseline Task 8 và ma trận Gate / OS của Task 9, 4. Verdict Q4 · Kết nối native theo từng host, 5. Đối chiếu §20, bảng crash và giới hạn phải giữ khi đóng, Baseline lịch sử tại pin Task 8 (`3527a99803059cb06b5120cd18edea2e1a828857`), Bàn giao SP1 đợt 2: kernel daemon, MCP shim và đường native, Không thuộc SP1 đợt 2 (hoãn đúng theo D1–D8 và spec §20) (+1 more)

### Community 126 - "test_outbox_durability_and_limits.py"
Cohesion: 0.08
Nodes (30): _clean_env(), _mk_event(), _mk_gap(), test_ack_is_durable_and_unknown_sequences_are_safe(), test_enqueue_and_read_pending_are_detached_from_caller_mutation(), test_enqueue_rejects_non_record_objects(), test_enqueue_survives_immediate_os_exit_after_commit(), test_outbox_100mb_default_smaller_cap_enospc_and_space_reclaim() (+22 more)

### Community 127 - "PermissionGuard"
Cohesion: 0.07
Nodes (25): PermissionGuard, guard(), secured_file(), test_ancestor_with_only_add_file_for_users_is_accepted(), test_ancestor_with_takeover_right_for_users_is_reported(), test_everyone_ace_is_reported(), test_fake_clock_advances_and_sets(), test_foreign_owned_ancestor_with_safe_looking_dacl_is_reported() (+17 more)

### Community 128 - "create_store_backup"
Cohesion: 0.07
Nodes (67): prune_backups(), expire_due(), ExpiryReport, Env, add_blob(), blob_in(), delete_blob_and_manifest_entry(), fake_backup() (+59 more)

### Community 129 - "continuity/sessions.py"
Cohesion: 0.13
Nodes (9): advance_producer_watermark(), evaluate_session_liveness(), _parse_iso_utc(), extract_long_running_checkpoint(), extract_long_running_with_source(), _lr_parse_iso_utc(), LivenessDecision, LongRunningCheckpoint (+1 more)

### Community 130 - "contextlib"
Cohesion: 0.01
Nodes (192): 1. Invariant, 2. Sibling sweep, 3. Lens table, Finding V1 (P1): Cache Wheel Session-Scoped & Khóa Nội Dung, Global Constraints, Ghi chú và tiêu chí riêng theo nhóm, Kỹ thuật được phép (chọn theo từng file), Task 2: Tối ưu từng file theo bảng mục tiêu (+184 more)

### Community 131 - "test_i4_r8_blob_verify_transient.py"
Cohesion: 0.18
Nodes (15): retry_backoff(), _durable(), _failing_blob_open(), _lease_and_resolve(), _payload(), _release(), _row(), _run_generic_daemon_transient_requeue() (+7 more)

### Community 132 - "Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2)"
Cohesion: 0.09
Nodes (18): Bảng điểm crash của SP1 (đợt 1 và kernel đợt 2), Capture Outbox và Ingest (`SP2-2`), Doctor `--fix` (SP1 đợt 4, I4-4), Handoff commit và C5 response flush (`SP2-4`), Job, accounting và revoke (SP1 đợt 2, Task 8.3), Ledger, Restore kỹ năng và pin (`SP3-2`), Session binding và Continuity worker (`SP2-3`) (+10 more)

### Community 133 - "test_writable_shim_observes_commit_unknown_before_release"
Cohesion: 0.09
Nodes (17): Câu hỏi cần chủ dự án quyết định, Ghi chú quy trình, Kết luận, Phát hiện, Review độc lập · Plan SP1 đợt 2 (daemon, MCP, kernel jobs), totals(), _binding_row(), _field_lineage() (+9 more)

### Community 134 - "_policy_grants.py"
Cohesion: 0.16
Nodes (17): approval_message(), begin_journal_turn(), _conflict(), _decode_grant_row(), _decode_turn(), end_recovery_grant_with_turn(), find_recovery_grant_for_journal(), _invalid() (+9 more)

### Community 135 - "_ScandirStatEntryProxy"
Cohesion: 0.08
Nodes (10): _ScandirIterProxy, _ScandirStatEntryProxy, _flip_action(), _do(), _do(), _do(), _do(), _win_not_found() (+2 more)

### Community 136 - "digest_tree"
Cohesion: 0.07
Nodes (40): _assert_hist_preadmission_fenced(), complete_backups(), fresh_root(), held_blob_moved_behind_a_linked_shard(), hex_of(), make_directory_link(), outside_blob_behind_a_linked_shard(), outside_directory() (+32 more)

### Community 137 - "_AdmittedOwnerSession"
Cohesion: 0.07
Nodes (3): _AdmittedOwnerSession, _claim_and_submit_job(), step_owner_work()

### Community 138 - "_log_rotate.py"
Cohesion: 0.18
Nodes (14): _finish_shifting(), _is_link_stat(), _map_busy_or_io(), _open_gate(), _parse_state(), _publish_move(), _recover_interrupted_rotations(), _require_non_link() (+6 more)

### Community 139 - "submit_episode"
Cohesion: 0.03
Nodes (73): 1.1 Bản đặc tả đã tham chiếu, 1.2 Ghim các nhánh & SHA tham chiếu, 1.4 Đầu mối phối hợp file dùng chung (sau khi ghim baseline SP2), 1. Ghim đặc tả và Baseline SP2 (SP3-0 mục 1 & mục 6), 2.1 Định nghĩa vận hành trước khi đo, 2.2 Ba thí nghiệm O11 (trạng thái thực thi: `not_run`), 2. Giao thức thực nghiệm O11 và trạng thái hiện tại (SP3-0 mục 1–4), 3.1 Giới hạn kích thước UTF-8 và cấu trúc skill (`proposed_pending_review`) (+65 more)

### Community 140 - "MirrorCandidate"
Cohesion: 0.33
Nodes (3): MirrorCandidate, WorkspaceMirrorReadPort, _mirror_candidate()

### Community 141 - "test_t8_review_w01_private_equivalence.py"
Cohesion: 0.11
Nodes (27): _blank(), _corpus(), _filtered(), _marker(), _new_phase(), _old(), _old_private(), _OldReject (+19 more)

### Community 142 - "_daemon_health.py"
Cohesion: 0.04
Nodes (46): historical_codes(), _live_layer2_degraded(), _live_only(), prepare_deep_health(), render_deep_health(), _require_stored_health_result(), commit_doctor_run_snapshot(), read_doctor_job_outcome_dto() (+38 more)

### Community 143 - "test_remediation_i2_t4a.py"
Cohesion: 0.13
Nodes (27): _auth_for(), _build_r02_plan(), _clone_closed_data_root(), _ctx_for(), _desc(), _expect_err(), _expect_ok(), FakeObserver (+19 more)

### Community 144 - "storage/skills.py"
Cohesion: 0.06
Nodes (38): I7 — Unguarded `SkillStore._read_conn()` inside active `KernelTx` write transactions, Re-Audit Minor #1 — Pending `OWNER -> PROJECT` parent head validation & uniform `variant_of` conflict handling, 1. R15-01 · P2 — Full 5-Field `sections` Dictionary Assertions Across Positive & Partial-Patch Paths (`tests/integration/test_sp3_skill_submission.py`), I3 — Missing Transactional CAS Closure Verification Before Head Flip, SkillScope, SkillSource, SkillStatus, db_of() (+30 more)

### Community 145 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.13
Nodes (27): test_p01_r2_glob_edge_near_miss_stays_with_a_blocked_twin(), test_p01_r2_glob_edge_pattern_is_enforced_next_to_the_shipped_defaults(), test_p01_r2_glob_edge_pattern_is_enforced_under_every_wrapper_combination(), test_p01_r2_glob_edge_token_is_redacted_and_keeps_the_other_wrappers(), test_p01_r2_glob_edges_need_a_kept_wrapper_character(), _apply(), _check(), _components() (+19 more)

### Community 146 - "Super-brain2: thiết kế hệ thống tổng thể"
Cohesion: 0.03
Nodes (58): 10. Context L0/L1/L2, 11.1 Mô hình 8 thành phần (từ harness2), 11.2 Review và apply, 11.3 Cổng duyệt ba lớp (Q18), 11.4 Đánh giá sau khi áp dụng, 11. Tự cải tiến và cổng duyệt, 12.1 Tín hiệu thụ động, 12.2 Holdout ngẫu nhiên (+50 more)

### Community 147 - "test_t9_checkout_spelling.py"
Cohesion: 0.12
Nodes (13): _FakeFs, __init__(), inode(), _fold(), _install(), _Node, _spelling(), test_a_symlink_entry_is_never_chosen() (+5 more)

### Community 148 - "test_outbox_r8_migration_and_limits.py"
Cohesion: 0.22
Nodes (11): _enqueue_hook(), _mk_event(), _record_digest(), _same_bucket_key(), _stream_dir(), test_r8_finding1_legacy_v1_v2_cursor_survives_gap_event_ack_and_backfills_digest(), test_r8_finding2_interrupted_migration_and_frame_reconcile_preserve_binding_count_cap(), _crash_post_bucket() (+3 more)

### Community 150 - "PolicySkillMixin"
Cohesion: 0.11
Nodes (20): apply_reconcile_skill_blocks_in_tx(), PolicySkillMixin, apply_policy_v10(), apply_policy_v9(), check_dr_lock_rows(), _decode_activation_grant(), _decode_dr_lock(), _decode_revocation() (+12 more)

### Community 151 - "inc2_child.py"
Cohesion: 0.04
Nodes (27): _handle(), test_t9_r05_win32_spawn_in_job_fail_closed_and_suspended_termination(), _wait_for_new_endpoint(), _child_main(), _current_win32_creation_ticks(), _emit(), inc2_child_env(), _run_migrate_child() (+19 more)

### Community 152 - ".reconcile_skill_blocks"
Cohesion: 0.16
Nodes (14): 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit, 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof, 4. P2 (C1) — Bounded Integer Parsing for `main.meta.schema_version` (`> 18` Digits / `ValueError`), 7.1 Original RED (observed on Round 6 tests BEFORE any `src/` or `schemas/` edits), 7.2 Observed GREEN & Static Checks (after all fixes & `I9` test enhancements), 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS), 7. Observed RED -> GREEN & Isolated Code Mutation Check Receipts, SP3-6 Codex Round 5 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts (+6 more)

### Community 153 - "test_remediation_c04_cas_shard_boundary.py"
Cohesion: 0.21
Nodes (18): attempt(), fresh_root(), make_directory_link(), make_readable_by_others(), outside_directory(), put_through_a_linked_new_shard(), read_through_a_linked_existing_shard(), same_shard_payload() (+10 more)

### Community 154 - "test_remediation_c08_r2_real_probe.py"
Cohesion: 0.13
Nodes (16): assert_ancestor_problem_is_a_reason(), fake_token_api(), windll(), FakeAdvapi32, _Function, independent_app_container_query(), insecure_parent(), problems() (+8 more)

### Community 155 - "test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches"
Cohesion: 0.11
Nodes (10): __init__(), StartedShard, test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches(), __init__(), _write_agg_worker(), __init__(), __init__(), __init__() (+2 more)

### Community 157 - "crash_cases.py"
Cohesion: 0.03
Nodes (146): Bảo đảm của chính ma trận, 1. Invariant, 2. Sibling sweep, 3. Lens table, Bảng Tiêu Chí A1–A7 Cho Các File Đã Sửa Trên `remediate-runtime-opt`, Finding Reseal2-P2b (P2): Tách Hai Nhánh Envelope Uncertain Theo Đặc Tả §6.5 (`crash_cases.py`, `sp1-crash-table.md`), test_doctor_fix_crash_matrix(), test_doctor_fix_positive_control_and_omission_detection() (+138 more)

### Community 158 - "test_i4_r8_doctor_integrity_settle.py"
Cohesion: 0.13
Nodes (19): blob_path(), _blocked_report(), _break_blob(), _durable(), _err_code(), _fail_terminal_once(), append_record(), _poke_until() (+11 more)

### Community 159 - "owner_entry.py"
Cohesion: 0.28
Nodes (11): _explicit_owner_adapters(), _is_abs_path(), main(), _OfflineRestoreArgs, _parse_owner_args(), _parse_restore_owner_args(), _run_migrate(), _run_restore() (+3 more)

### Community 160 - "make_operator_executor"
Cohesion: 0.21
Nodes (8): _await_owner_future(), _check_live_budget(), execute(), _fix_on_owner(), _phase1(), _phase3(), _phase3_doctor(), slow()

### Community 161 - "test_claude_and_codex_adapters_extract_verified_events_enforce_checkout_scope_and_fail_closed"
Cohesion: 0.14
Nodes (14): 2.1 Danh tính phiên gắn kép hai kho (`session_ref`), 2.2 Hồ sơ người nhận theo đoạn phiên (`SessionSegment`), 2.3 Phân loại `ExposureEvidence` trên từng `Event` / item (§7.2, §8.10), 2. Hồ sơ người nhận theo `SessionSegment` & Bằng chứng tiếp xúc `ExposureEvidence` (§7.2, §8.10), 11-Lens Self-Audit, classify_exposure_evidence(), ExposureEvidence, ModelExchangeProof (+6 more)

### Community 162 - "AuthGate"
Cohesion: 0.06
Nodes (8): Đã hoàn thiện trong kernel SP1 đợt 2, AuthGate, AtomicRequestAuthState, _MutableRequestAuthState, update_credential_capability_bindings(), ShallowHealthMeta, RequestAuthView, _seed_valid_view()

### Community 163 - "_doctor_fix_wiring.py"
Cohesion: 0.07
Nodes (19): DoctorOperatorTicket, build_interrupted_fix_response(), parse_fix_request_body(), execute_fix(), _authorize(), _live_rt(), _stop(), _store_action() (+11 more)

### Community 165 - "bootstrap_templates.py"
Cohesion: 0.12
Nodes (19): _adopt_legacy(), BootstrapPlan, BootstrapTargetPlan, build_capture_hook_command(), _capture_handler(), _check_chain_no_links(), _checkout_capture_paths(), codex_layer2_rules_text() (+11 more)

### Community 166 - "_posix_dev_ino_sim"
Cohesion: 0.06
Nodes (33): _clone_stat_with_dev_ino(), _is_within_exact_components(), _posix_dev_ino_sim(), _alloc_fd(), close(), _lex_norm(), _sim_close(), _sim_lstat() (+25 more)

### Community 167 - "WorkspaceBinding"
Cohesion: 0.06
Nodes (24): Kiểm tra lại bản sửa, Kết luận đối chiếu, Quy trình release, Từng finding và cách xử lý, Đối chiếu review ngoài · SP1 đợt 2, Kết quả kiểm tra lại và provenance, Scope và gate, Xử lý từng nhận xét (+16 more)

### Community 168 - "TransportHarness"
Cohesion: 0.09
Nodes (3): replies_done(), submit(), TransportHarness

### Community 169 - "spawn"
Cohesion: 0.15
Nodes (12): _bounded_failure(), spawn(), test_answer_before_reading_the_whole_request_fails_closed(), test_close_of_worker_ignoring_eof_is_bounded_and_kills_it(), test_close_reports_nonzero_exit_with_diagnostics(), test_hung_worker_times_out_with_diagnostics_and_is_gone(), test_malformed_response_fails_closed_and_ends_worker(), test_quiet_worker_answers_in_order_and_closes_cleanly() (+4 more)

### Community 170 - "test_reconcile_journals_r21_case93_case107_and_trust_reset"
Cohesion: 0.23
Nodes (13): _create_md_proposal(), Ctx, _now_utc_fn(), _open_ctx(), _run_reconcile(), _seed_partial_apply(), _fail_second(), _sign() (+5 more)

### Community 171 - "test_bounded_worker.py"
Cohesion: 0.15
Nodes (19): _win32_process_creation_ticks(), _assert_alive_then_end(), _bounded(), open_session(), _pid_of(), _process_gone(), test_both_historical_workers_use_the_bounded_harness(), test_inc2_child_close_is_bounded_when_descendant_holds_stdout() (+11 more)

### Community 172 - "test_outbox_r9_ack_cursor_bounds.py"
Cohesion: 0.27
Nodes (7): _ack(), _enqueue_hook(), _mk_event(), _stream_dir(), test_r9_p1_sparse_ack_boundary_v3_upgrade_retry_and_new_enqueue(), test_r9_p1_v3_boundary_upgrade_via_pending_binding_and_gap_and_ack_page_cap(), _write_cursor_json()

### Community 173 - "inc3_i34_crash_child.py"
Cohesion: 0.33
Nodes (9): _adapters_for(), main(), _mark(), _process_start(), _run_restore_store(), _run_serve_recover(), _on_ready(), _run_serve_recover_stop() (+1 more)

### Community 174 - "FakeMonotonicClock"
Cohesion: 0.01
Nodes (129): B · T7a stdio độc lập, T7b nối daemon, SP2-1 · Hợp đồng `mcp-tools-v2`, handshake `schema_digest` và kênh wire nội bộ, Task 1: Ổn định các test đang fail hoặc chập chờn dưới tải, CaptureClient, connect(), _has_connection_close(), LoopbackClient, LoopbackTarget (+121 more)

### Community 175 - "ReviewWebServer"
Cohesion: 0.04
Nodes (23): ReviewSession, open_review_web_server(), _esc(), render_review_html(), _extract_session_cookie(), _HttpReject, _json_bytes(), ReviewWebServer (+15 more)

### Community 176 - "test_owner_driver_non_release_error_quiesced_and_timeout_logging"
Cohesion: 0.11
Nodes (15): test_unrelated_process_creation_reads_cannot_cost_the_live_fd_sighting(), advance_close_on_unrelated_stat(), open_file(), read_text(), _closure_fn(), _conn_state(), _is_linux_stat(), _safe_hooks() (+7 more)

### Community 177 - "Path"
Cohesion: 0.16
Nodes (9): _check_by(), _checks_in(), _init_root(), _local_durable_fs(), _make_os(), _ReadOnlyPublisherProxy, test_doctor_bounded_cas_and_privacy_caps_emit_reason(), probe_capture() (+1 more)

### Community 178 - "Kế hoạch trích xuất Super-brain2"
Cohesion: 0.14
Nodes (13): 1. Nguồn và mục tiêu, 2. Vì sao không copy nguyên được (số đo trên `f83271d`), 3. Kiến trúc đích, 4. Hàng rào tự động (Giai đoạn 0, làm trước khi chuyển code), 5. Phạm vi và thứ tự chuyển, 6. Quy trình chuyển một module, 7. Quyết định cần chủ dự án chốt, 8. Rủi ro (+5 more)

### Community 179 - "test_i4_a1_a2_job_lifecycle.py"
Cohesion: 0.04
Nodes (70): find_active_doctor_job(), StorageDoctorReader, _complete_direct_startup(), _enqueue_jobs_on_owner(), _seed(), _op(), _fault_commit_run_ack_once(), _fault_lease_ack_once() (+62 more)

### Community 180 - "_Run"
Cohesion: 0.12
Nodes (3): _sensitive_key(), _Run, _TextScans

### Community 181 - "IdGenerator"
Cohesion: 0.38
Nodes (7): id_timestamp_ms(), IdGenerator, test_clock_rollback_keeps_ids_increasing(), test_counter_overflow_borrows_a_millisecond(), test_id_timestamp_ms_reads_the_embedded_timestamp(), test_ids_are_v7_and_strictly_increasing_across_4096_in_one_ms(), test_ids_from_threads_are_unique()

### Community 182 - "full_fsync"
Cohesion: 0.27
Nodes (8): full_fsync(), FakeFcntl, file_fd(), spy_fsync(), test_darwin_full_fsync_failure_still_fails(), test_darwin_full_fsync_falls_back_to_fsync_where_unsupported(), test_darwin_full_fsync_uses_f_fullfsync(), test_full_fsync_elsewhere_is_fsync()

### Community 183 - "test_native_hook_config_schema.py"
Cohesion: 0.31
Nodes (16): _checkout(), _expected_argv(), _legacy_applied_claude(), _legacy_object(), _preview(), test_a_checkout_bootstrapped_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_codex_checkout_with_the_legacy_hook_object_upgrades_to_matcher_groups(), test_a_drifted_legacy_claude_bootstrap_is_a_conflict() (+8 more)

### Community 184 - "inc3_crash_cases.py"
Cohesion: 0.10
Nodes (38): _context(), test_apply_journal_crash_matrix(), test_case_107_corrupt_backup_halts_rollback_recovery_required(), test_interrupted_rollback_resume_after_crash_through_wheel(), test_matrix_detects_omitted_i33_crashpoint(), test_positive_control_apply_succeeds_without_fault_env(), test_reset_signers_between_crash_and_restart_marks_recovery_required(), _write_json() (+30 more)

### Community 185 - "Any"
Cohesion: 0.17
Nodes (4): _BrokenStdout, _EgressPolicy, _eligible(), _NoRestriction

### Community 186 - "Path"
Cohesion: 0.16
Nodes (4): _BasePublisher, _onedrive_reasons(), _rename_noreplace(), DurabilityReport

### Community 187 - "test_imports.py"
Cohesion: 0.16
Nodes (19): Task 1: Scaffold dự án và hàng rào kiến trúc, _edges(), files_over(), find_fault_hooks(), find_package_cycles(), visit(), find_violations(), _imports() (+11 more)

### Community 188 - "Path"
Cohesion: 0.08
Nodes (25): _acl_or_mode(), _assert_cli_error(), _assert_completed_fix_json(), _assert_error_envelope(), _base_utc_now(), _call_operator_json(), _check_by(), _init_store_with_tls() (+17 more)

### Community 189 - "test_p2_12_periodic_schedule_dedup_backward_clock_and_restore_reset"
Cohesion: 0.06
Nodes (16): _assert_backward_jump_defers_schedule(), _assert_clean_stop(), _assert_periodic_schedule_settled(), _attach_owner_wait_spy(), _ControllableOffsetClock, _install_schedule_and_commit_spies(), _spied_schedule(), _OwnerWaitSpy (+8 more)

### Community 190 - "SkillService"
Cohesion: 0.09
Nodes (30): C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of`, C3 — Resource `executable` loss on text-only `skill_patch` & denylist risk classifier gaps, Critical Findings, 1. R10-01 · P2 (I10) — Anchor Legacy Markdown Recovery on Known `title` (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R11-01 · P2 (I10) — Evaluate All Candidates Before `expected_title` Anchoring in `extract_sections_strict` (`_kernel_skills.py`), 1. R12-01 · P2 (I10) — Fail-Closed Single-Boundary `## When to Use` Recovery Without Metadata Title Anchoring (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`), 1. R13-01 · P2 (I10) — Reject Any Second Fence-Balanced Decomposition Across `w_candidates[1:]` (`_kernel_skills.py`, `test_sp3_skill_submission.py`), 1. R14-01 · P2 · I10 — `[1, 0, 1]` 3-Candidate Dual-Split Tests & `w_candidates[1:2]` Mutation Proof (`tests/integration/test_sp3_skill_submission.py`) (+22 more)

### Community 191 - "collect"
Cohesion: 0.10
Nodes (6): assess(), collect(), EnvironmentFacts, EnvironmentProbe, OsEnvironmentProbe, PathFacts

### Community 192 - "CaptureDoctorSnapshot"
Cohesion: 0.07
Nodes (29): 2. Đọc báo cáo, Mẫu output đã lọc (`brain doctor --config <ABS> --json`), host_platform(), build_sp2_capture_probe(), _classify_provenance(), run_m1_handover_probe(), Sp2CaptureProbeAdapter, _make() (+21 more)

### Community 193 - "_NonOwnerParentPermissions"
Cohesion: 0.12
Nodes (6): _make_dir_link(), _NonOwnerParentPermissions, test_r03_staging_rejects_dotdot_journal_id_preexisting_file_and_allows_non0700_parent(), stat_physical_identity(), test_r03_win_stat_physical_reads_link_attrs_from_opened_handle(), _toctou_create()

### Community 194 - "test_remediation_i2_t5.py"
Cohesion: 0.15
Nodes (22): _accounting_states(), _AccountingStatesTx, _clone_closed_data_root(), _expect(), _holds(), _invocation(), _job_row(), _ledger_len() (+14 more)

### Community 195 - "LockHandle"
Cohesion: 0.08
Nodes (8): LockFactory, LockHandle, LockProbePort, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _SpyNoAcquireLocks, _PortOnlyLockFactory, _PortOnlyLockHandle

### Community 196 - "test_i2_close_01_canonical_compat.py"
Cohesion: 0.14
Nodes (19): _assert_backup_rejected(), _assert_manifest_raw_u007f(), _Choice, _DictSub, _FloatSub, _ListSub, _pre_r41_json(), _rewrite_manifest_pre_r41() (+11 more)

### Community 197 - "test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths"
Cohesion: 0.11
Nodes (5): _make_dir_link(), test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths(), __init__(), object_problems(), __init__()

### Community 198 - "v5_ready_stage_clone"
Cohesion: 0.16
Nodes (8): _tamper_restore_epoch(), test_store_v5_invalid_restore_epoch_rejected_on_open_and_ready_swap(), case101_seeded_clone(), Case101Tpl, v5_live_clone(), v5_ready_stage_clone(), _V5LiveTpl, _V5ReadyTpl

### Community 200 - "doctor_probes_sp2.py"
Cohesion: 0.15
Nodes (17): 2. Năm mặt kiểm, DoctorReport, _eval_bootstrap_drift(), _eval_capture(), _eval_deep_health(), _eval_layer2(), _eval_permissions(), evaluate_m1_surfaces() (+9 more)

### Community 201 - "_skill_delivery_store.py"
Cohesion: 0.09
Nodes (13): has_unresolved_pin_loss_sql(), list_active_candidates_sql(), list_pins_for_repo_sql(), read_delivered_skill_items_sql(), read_skill_delivery_item_sql(), read_skill_get_result_sql(), record_skill_delivery_tx(), record_skill_get_result_tx() (+5 more)

### Community 203 - "test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations"
Cohesion: 0.09
Nodes (5): test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations(), _crash_end(), _pause_once(), _run_with_exec_reject_lstat(), _lstat_exec_reject_eio()

### Community 204 - "_remove_gate_worktree"
Cohesion: 0.07
Nodes (20): _clean_env(), _remove_gate_worktree(), _worktree_identity(), FakeRunner, _init_temp_git_repo(), run_with(), test_failed_preflight_is_not_accepted(), test_failed_uv_sync_is_not_accepted_and_worktree_is_removed() (+12 more)

### Community 205 - "serve"
Cohesion: 0.07
Nodes (20): serve(), fail_second_start(), _bg(), _on_ready(), _on_ready(), _run(), _Case, test_stop_signal_is_contained_through_serve_lifecycle_and_cleanup_keeps_order() (+12 more)

### Community 206 - "open_cloned_runtime"
Cohesion: 0.08
Nodes (36): Các điểm plan đã đúng, đối chiếu với code, 1. Invariant, 2. Sibling sweep, 3. Lens table, Bảng đo T01–T25 + file đã sửa (`diag-remediate-v11/py3.14` & `py3.11`, tổng thời gian `testcase` theo file), Finding V2 & W2 (P1): Runner `scripts/gate.py` & Tối Ưu Ngắn Thực Chất + Task 5, 3. Lens Table (Audited on Both Repaired and New Surface), migrate_database() (+28 more)

### Community 207 - "test_t8_closure_privacy_r2_gates.py"
Cohesion: 0.09
Nodes (24): _gate_open(), _both_paths(), _expand_class(), _filtered(), _fixed_token_failures(), fixed_token_samples(), _key_value_cases(), key_value_names() (+16 more)

### Community 208 - "SkillGetResultView"
Cohesion: 0.12
Nodes (4): _apply(), _apply(), _apply_disabled(), SkillGetResultView

### Community 209 - "test_kinds.py"
Cohesion: 0.10
Nodes (25): Review vòng 3, EntryKind, _invalid(), validate_envelope(), test_conflicting_core_kind_or_holder_name_is_refused(), test_explicit_holder_projection_is_not_registered_twice(), test_holders_and_core_kinds_are_registered_by_default(), invalid() (+17 more)

### Community 211 - "test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks"
Cohesion: 0.08
Nodes (5): test_raising_future_callbacks_log_static_code_without_leaking_exception_text_or_traceback(), test_stop_applies_shared_cutoff_to_arbiter_join_and_reports_overrun_when_arbiter_callback_blocks(), _hold_owner_c(), _on_ready_c(), _run_serve_c()

### Community 212 - "_fsync_directory"
Cohesion: 0.21
Nodes (7): _fsync_directory(), sync_directory_strict(), directory_fd_from_a_file(), fail_full_fsync(), full_fsync(), test_directory_fsync_failure_still_fails(), test_unsupported_directory_fsync_is_skipped()

### Community 213 - "assert_not_stored_policy_not_holder_ack_pair"
Cohesion: 0.38
Nodes (4): evaluate_takeover_edit_gate(), HandoffTakeoverEditDecision, test_takeover_edit_gate_scopes_not_stored_policy_to_open_handoff_takeover(), gate()

### Community 214 - "test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification"
Cohesion: 0.14
Nodes (4): test_startup_prepublish_tls_naive_clock_and_post_rebuild_verification(), _is_endpoint_target(), publish(), write_new()

### Community 215 - "test_faults.py"
Cohesion: 0.18
Nodes (11): read_pause_marker(), run_python(), test_crashpoint_is_inert_for_other_names(), test_crashpoint_reports_hit_and_exits_86(), test_disabled_crashpoint_neither_pauses_nor_crashes(), test_disabling_other_crashpoints_changes_nothing(), test_every_crashpoint_is_also_a_pausepoint(), test_pausepoint_blocks_until_a_line_arrives_on_stdin() (+3 more)

### Community 216 - "Counter"
Cohesion: 0.23
Nodes (7): append(), committed_state(), Counter, open_v1_and_append(), registry(), test_handler_downgrade_with_live_tables_is_refused_before_any_write(), test_the_matching_version_still_opens_writes_and_rebuilds()

### Community 217 - "LineageRef"
Cohesion: 0.08
Nodes (23): D6. Privacy và lineage trước khi mở đường ghi, admit_client_sources(), evaluate_egress_eligibility(), lineage_field(), local_deadline_ns(), redact_lineaged_field(), union_lineage(), LineagedField (+15 more)

### Community 218 - "test_tls_expiring_health_zero_request_io_while_periodic_doctor_due"
Cohesion: 0.15
Nodes (19): _bg_frame(), _capture_sql_trace(), _trace(), _in_bg(), _spy_read_tls(), _spy_sqlite_connect(), _traced_doctor_step(), _traced_doctor_worker() (+11 more)

### Community 219 - "JsonValue"
Cohesion: 0.02
Nodes (61): 2. Sibling Sweep, I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking, Contract dùng chung, dispatch(), KernelDispatcher, KernelToolDomain, PreparedEffect, render_current() (+53 more)

### Community 220 - "test_t8_closure_normalize.py"
Cohesion: 0.38
Nodes (9): _at(), _containers(), _episode(), _mutate(), test_c04_mutating_any_nested_input_container_leaves_result_unchanged(), test_c04_mutating_any_nested_result_container_leaves_input_unchanged(), test_c04_no_result_container_is_an_input_container(), test_c04_positive_control_result_equals_input_content() (+1 more)

### Community 221 - "FakeClock"
Cohesion: 0.03
Nodes (84): init_store(), InitReport, InitRequest, compute_init_request_digest(), SignerEnrollment, _arm_run_owner_spy(), _count_nonces(), _enroll_body() (+76 more)

### Community 222 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 223 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 224 - "The lenses"
Cohesion: 0.11
Nodes (17): 10. Evidence and oracles, 11. The document agrees with itself, 1. Crash between two durable steps, 2. Restore, rollback and migration rewind state, 3. Old binaries, old data, version fences, 4. Every path to the same invariant, 5. Concurrency, shutdown and cutoffs, 6. Authority, identity and scope (+9 more)

### Community 225 - "_patch_doctor_enqueue_busy"
Cohesion: 0.24
Nodes (4): _EnqueueTx, _patch_doctor_enqueue_busy(), _on_queued(), _transact()

### Community 226 - "_Glob"
Cohesion: 0.15
Nodes (3): _Glob, _glob_units(), _unit_regex()

### Community 227 - "with"
Cohesion: 0.27
Nodes (17): steps, steps, steps, steps, steps, continue-on-error, if, name (+9 more)

### Community 228 - "test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards"
Cohesion: 0.12
Nodes (3): _dummy_profile(), test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards(), object_problems()

### Community 229 - "json_hook_groups.py"
Cohesion: 0.16
Nodes (14): _argv_runs_hook(), _current_part(), _event_list(), extract_hook_groups(), _is_legacy_object(), is_managed_group(), is_managed_handler(), _managed_only() (+6 more)

### Community 230 - "KernelBridge"
Cohesion: 0.04
Nodes (6): 7.4 Sổ bàn giao (Q21), _dispatch(), KernelBridge, ArtifactSendAttempt, SendAttemptCompletion, _FailingReadAttemptPort

### Community 231 - "test_t8_closure_wire.py"
Cohesion: 0.22
Nodes (15): _accepted(), _at_size(), _body_len(), _command(), _nested(), _refused(), test_c03_array_length_boundary(), test_c03_body_exactly_at_size_cap_is_accepted() (+7 more)

### Community 232 - "_drive"
Cohesion: 0.20
Nodes (6): _belongs(), _Clock, _drive(), _Scenario, test_c07_overlapping_requests_never_emit_an_ok_sample_with_another_requests_spans(), test_c07_positive_control_sequential_requests_give_ok_samples_with_own_spans()

### Community 233 - "test_remediation_c04_r6_backup_container_perms.py"
Cohesion: 0.35
Nodes (6): backup_with_a_later_live_blob(), loosen(), loosen_target(), test_restore_store_refuses_a_backup_directory_that_is_not_owner_only_and_copies_nothing(), test_the_backup_contract_directories_are_these(), test_verify_backup_refuses_a_backup_directory_that_is_not_owner_only()

### Community 234 - "Trace"
Cohesion: 0.15
Nodes (8): error_code(), main(), pin(), Trace, exchange(), hooks(), reserved(), response()

### Community 235 - "continuity_refresh_handler"
Cohesion: 0.20
Nodes (3): ContinuityExecutorPort, _RuntimeLike, WorkerJobContext

### Community 236 - "_continuity_schema.py"
Cohesion: 0.18
Nodes (12): 1. Invariant, 2. Sibling Sweep, Finding 3 (P2) — Strict DDL Contract Verification in Store v8 Migration (`_handoff_schema.py`), apply_capture_store_v6(), apply_continuity_store_v7(), _create_continuity_tables(), _create_link_table(), _create_sweep_table() (+4 more)

### Community 238 - "physical_fs.py"
Cohesion: 0.06
Nodes (40): Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`), _append_thread_lock(), atomic_append_no_follow(), _ByHandleFileInfo, _ensure_trusted_dir(), _FileIdInfo, _Filetime, _nearest_existing() (+32 more)

### Community 239 - "test_i4_r7_remediation.py"
Cohesion: 0.08
Nodes (29): _verified_ssh_scratch_dir(), _ensure_scratch_base(), _adapters_with_secure_hook(), _grant_inheritable_admin_ace(), _on_stat(), _wrapped(), _plant_squatter_hook(), _plant_once() (+21 more)

### Community 240 - "gate-windows-worker"
Cohesion: 0.17
Nodes (15): strategy, strategy, strategy, strategy, if, name, runs-on, strategy (+7 more)

### Community 241 - "SkillRestoreStageHook"
Cohesion: 0.11
Nodes (17): I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden), I4 — DR reconciliation (`reconcile_skill_blocks`) & restore (`SkillRestoreStageHook`) missing identity, epoch, resource-quarantine, and corrupt-live-DB handling, Important Findings, M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note, M4 — Strengthened SP3 verification & schema oracles (Lens #10), Minor Findings, Re-Audit Important #1 — Stale `(11, 8)` / capability expectations & real restore/privacy regressions uncovered by full suite, SP3-6 Independent Review Remediation — 3-Part Fix Notes (`C1–C5`, `I1–I7`, `M1–M4`) (+9 more)

### Community 242 - "test_t8_closure_privacy_r5_shapes.py"
Cohesion: 0.38
Nodes (10): _filtered(), _kv_with(), _patch(), test_r5_added_fixed_shape_is_applied_to_every_match(), test_r5_added_key_value_alternative_shape_is_applied(), test_r5_positive_control_unpatched_text_without_a_match_is_kept(), test_r5_wider_shipped_auth_header_rule_redacts_new_matches(), test_r5_wider_shipped_auth_scheme_rule_redacts_new_matches() (+2 more)

### Community 244 - "PolicySessionMixin"
Cohesion: 0.15
Nodes (3): SessionBindingRecord, _decode_binding(), PolicySessionMixin

### Community 245 - "SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts"
Cohesion: 0.12
Nodes (15): 4. Important #2 (I7) — Immutable Outcome Checkout Provenance, 7. Important #5 (I10) — Lossless Partial `skill_patch` via `sections_json`, 8. Important #6 — Crash Matrix, Recovery Conflict Semantics & Rejection Crashpoints, 9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment, Isolated Behavioral Mutation Receipts (4 Mutants Killed & Restored), Observed Check & Test Receipts, SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts, Verification & Behavioral Mutation Receipts (Bug-Proof Testing) (+7 more)

### Community 246 - "3. Verbatim Isolated Mutation Diffs & Receipts"
Cohesion: 0.22
Nodes (8): 3.1 Mutant 1 (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`), 3.2 Mutant 2a (`R14-02` — Case A insertion check `:2232` & `:2235`), 3.3 Mutant 2b1 (`R14-02` — Case A baseline `:2232` only; `:2235` & `:2239` pass, `:2241` fails), 3.4 Mutant 2b2 (`R14-02` — Case A rename `:2232` & `:2239`; `:2235` passes, `:2239` fails), 3.5 Mutant 2c (`R14-02` — Case A post-reopen `:2265`), 3. Verbatim Isolated Mutation Diffs & Receipts, 4. Final GREEN & Static Checks (after final edit & all restorations), SP3-6 Codex Round 14 Remediation — 3-Part Fix Notes, Verbatim Diffs & Mutation Receipts

### Community 247 - "durable.py"
Cohesion: 0.16
Nodes (19): Task 5: `durable_publish` và mức độ bền, _components(), DarwinPublisher, _detect_darwin(), detect_fs(), _detect_linux(), _detect_windows(), _existing_ancestor() (+11 more)

### Community 248 - "os/workspaces.py"
Cohesion: 0.10
Nodes (22): build_registration(), canonical_remote_locator(), _file_locator(), _fold(), _host_port(), _invalid(), _is_absolute(), _is_within_checkout() (+14 more)

### Community 249 - "test_hook_deadline_gap.py"
Cohesion: 0.10
Nodes (16): 3. Lens table, _age_ns_darwin(), _age_ns_linux(), _age_ns_windows(), process_start_monotonic_ns(), _entry_start_ns(), _event_stdin(), _run_main() (+8 more)

### Community 250 - "SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive"
Cohesion: 0.25
Nodes (7): 2. R15-02 · P3 — Exact Runnable Commands, Honest Excerpt Labeling & Un-Elided Raw Archive (`mutants_r16.log`, `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md`), 3.1 `Mutant 1` (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`), 3.2 `Mutant R15-01` (`src/superbrain/storage/_skill_models.py:188` empty `harness_notes` `""` -> `None`), 3.3 Case A `Mutant 2a`, `2b1`, `2b2`, `2c` & Post-Revert GREEN (`mutants_r16.log:145-924`), 3. Isolated Mutation Receipts & Exact Runnable Commands (Full Un-Elided Logs in `mutants_r16.log`), 4. Final GREEN & Static Checks (strictly after final code/test edit & all restorations), SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive

### Community 251 - "store_factory"
Cohesion: 0.25
Nodes (3): _Opened, _opened(), store_factory()

### Community 252 - "RealPytestRunner"
Cohesion: 0.26
Nodes (5): RealPytestRunner, reasons_naming(), run_gate_on(), test_a_run_with_a_non_strict_xpass_is_not_accepted(), test_passes_and_expected_failures_are_still_classified_as_such()

### Community 254 - "core/errors.py"
Cohesion: 0.02
Nodes (118): evaluate_shallow_health(), continuity_refresh_handler(), sweep_legacy_continuity_copies(), compute_canonical_payload_hmac(), compute_idempotency_key_hash(), compute_request_hmac(), is_idempotency_expired(), tool_uses_idempotency() (+110 more)

### Community 255 - "LedgerEntry"
Cohesion: 0.05
Nodes (34): PolicyView, _StaticRoPolicyView, _apply_provider_settled(), _corrupt(), _int(), JobsProjection, _meta(), _one_row() (+26 more)

### Community 256 - "test_remediation_c05_shard_parent_sync.py"
Cohesion: 0.24
Nodes (5): FailingParentSync, test_a_real_io_error_from_the_directory_sync_primitive_fails_the_put_and_is_retried(), test_an_unsupported_directory_sync_degrades_without_failing_the_put(), test_retry_after_a_failed_cas_sync_syncs_cas_again_before_returning(), test_retry_through_store_content_syncs_cas_before_the_ref_is_written()

### Community 258 - "test_t8_closure_privacy_r4_literals.py"
Cohesion: 0.35
Nodes (7): _filtered(), optional_literal_shape(), test_r4_added_key_value_alternative_ending_in_escape_then_literal_is_redacted(), test_r4_added_shape_with_optional_literal_redacts_both_spellings(), test_r4_escape_alternative_near_misses_are_kept(), test_r4_optional_literal_shape_near_misses_are_kept(), _with_alternative()

### Community 260 - "test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access"
Cohesion: 0.24
Nodes (3): _read_from_wheel(), test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access(), __enter__()

### Community 261 - "host_version.py"
Cohesion: 0.20
Nodes (7): _parse_version_line(), probe_installed_host_version(), probe_observed_host_versions(), find_host_executable(), _is_link_or_non_regular(), probe_windows_codex_appx_version(), run_host_version_command()

### Community 262 - "map_os_error"
Cohesion: 0.15
Nodes (9): _is_disk_full(), map_os_error(), _lock(), OsLockFactory, _OsLockHandle, _OsOutboxFileLock, _Overlapped, _probe_held_os() (+1 more)

### Community 263 - "Super-brain2 Parallel Development Implementation Plan"
Cohesion: 0.17
Nodes (12): A · Tiếp tục và đóng Task 6b, C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim, Global Constraints, Ngân sách full gate, Phân công có thể bắt đầu song song, Phần có thể làm song song sau SP1 đợt 2, Quy tắc tích hợp, Quyết định ngày 01/12/2026 cho các mốc nội bộ trên Windows (+4 more)

### Community 264 - "Path"
Cohesion: 0.15
Nodes (10): _CrossVolumePhysicalFs, _make_dir_link(), test_physical_identity_does_not_follow_links_and_rejects_surrogate_ancestor(), test_physical_identity_missing_file_dir_and_same_path_replacement(), test_posix_append_never_drops_a_record_when_its_lock_stays_contended(), test_posix_publish_no_replace_hardlink_fallback_preserves_late_target(), test_publish_no_replace_preserves_physical_id_and_refuses_late_target(), test_select_apply_staging_dir_same_and_cross_volume_keeps_git_clean() (+2 more)

### Community 265 - "steps"
Cohesion: 0.26
Nodes (12): EVENT_BASE, EVENT_NAME, steps, steps, env, id, if, name (+4 more)

### Community 266 - "ast"
Cohesion: 0.26
Nodes (7): _ctx_names(), _name(), test_w02_checker_accepts_the_owner_shape(), test_w02_checker_refuses_breaches(), test_w02_only_the_owner_path_sets_canonical_payload_from_verified_bytes(), _tree(), violations()

### Community 267 - "architecture/test_remediation_i2_os01.py"
Cohesion: 0.30
Nodes (10): make_package(), find_os_boundary_violations(), _is_forbidden_module(), _is_os_adapter_path(), OsBoundaryViolation, _scan_file(), test_no_os_branching_outside_os_adapters(), test_scanner_allows_os_adapters_and_non_platform_stdlib_uses() (+2 more)

### Community 269 - "test_a_retry_in_a_new_process_syncs_cas_before_the_ref"
Cohesion: 0.28
Nodes (7): FailingParentSync, held(), store(), test_a_retry_in_a_new_process_syncs_cas_before_the_ref(), observed(), test_a_retry_whose_cas_resync_fails_again_fails_and_records_no_ref(), test_the_put_after_a_failed_resync_syncs_cas_again()

### Community 270 - "sp2_crash_child.py"
Cohesion: 0.19
Nodes (12): main(), _mark(), _process_start(), _run_capture_serve(), _on_ready(), _run_continuity_worker(), _run_handoff_serve(), _on_ready() (+4 more)

### Community 271 - "gate-macos-aggregate"
Cohesion: 0.18
Nodes (10): env, T9_TEST_SEAL_R19_SHA256, if, name, needs, runs-on, timeout-minutes, jobs (+2 more)

### Community 273 - "test_t8_closure_prequeue.py"
Cohesion: 0.15
Nodes (12): 1. P1 (I8) — Explicit Handoff `artifact_kind` Preservation Across Normalization, Pre-Queue Admission, and Legacy HMAC Verification, _decode_scope(), reconstruct_queued_call(), validate_nonneg_int_tuple(), QueuedKernelRequest, _canonical(), _content(), _non_canonical_variants() (+4 more)

### Community 274 - "_tls_identity.py"
Cohesion: 0.26
Nodes (7): ExpectedDaemonIdentity, _fallback_from_policy(), _load_server_cert(), _mismatch(), resolve_expected_identity(), _same_endpoint(), verify_profile_tls_identity()

### Community 276 - "Phát hiện"
Cohesion: 0.20
Nodes (10): Báo cáo review độc lập SP3-0, F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7, F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống, F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất, F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Phát hiện (+2 more)

### Community 277 - "Phát hiện cần xử lý"
Cohesion: 0.20
Nodes (10): Báo cáo re-review độc lập SP3-0 · Vòng 2, Kết quả đối chiếu F1–F6, Phát hiện cần xử lý, Phạm vi, R2-01 · P1 · Restore cả hai kho thiếu quy tắc thu hồi skill không hết hạn, R2-02 · P2 · Quy tắc từ chối epoch cũ loại cả revision còn trong snapshot, R2-03 · P2 · Fixture O5 buộc đề cử lesson chưa active, R2-04 · P1 · Đường khôi phục activation bỏ ngỏ kiểm quyền hiện hành (+2 more)

### Community 279 - "worker"
Cohesion: 0.33
Nodes (9): worker(), close(), commit(), connect(), execute(), rollback(), span(), wrap() (+1 more)

### Community 280 - "test_profile_requires_exact_owner_only_paths_and_types"
Cohesion: 0.33
Nodes (5): _broaden_dir_permissions(), _broaden_file_permissions(), _make_secure_dir(), test_profile_refuses_replaced_file_and_unverified_cwd(), _write_secure_file()

### Community 282 - "main.py"
Cohesion: 0.33
Nodes (10): _is_valid_abs_path(), _is_valid_wait_ms(), main(), _parse_bootstrap_args(), _parse_cli_args(), _parse_doctor_args(), _parse_restore_args(), _parse_review_args() (+2 more)

### Community 283 - ".at"
Cohesion: 0.04
Nodes (72): Task 13: Backup và verifier tự rút thông tin từ DB, Task 2 · Schema, principal và policy authority, reset_signers(), ResetReport, _run_init(), kernel_store_extensions(), migrate_offline(), OfflineMigrationReport (+64 more)

### Community 284 - "application/maintenance.py"
Cohesion: 0.05
Nodes (30): _check_approval_envelope(), _format_preview_payload(), challenge_from_issued(), diff_to_json(), parse_offline_approval(), verify_backup_signer_record_dr(), verify_ssh_proof(), outcome_to_json() (+22 more)

### Community 285 - "WindowsPublisher"
Cohesion: 0.16
Nodes (12): _move_file_ex(), WindowsPublisher, _winerror(), FlakyMoveFileEx, staged(), test_persistent_sharing_violation_is_filesystem_busy(), test_transient_sharing_violation_is_retried(), test_windows_disk_full_maps_to_storage_full() (+4 more)

### Community 286 - "portability"
Cohesion: 0.22
Nodes (8): jobs, portability, name, permissions, contents, if, needs, runs-on

### Community 287 - "test_t8_closure_privacy_r3_casefold.py"
Cohesion: 0.29
Nodes (5): added_shape(), _filtered(), test_r3_added_case_insensitive_fixed_shape_is_redacted_on_both_branches(), test_r3_added_case_insensitive_shape_near_misses_are_kept(), test_r3_existing_case_insensitive_key_value_rule_matches_folded_spelling()

### Community 289 - "intercept_sends"
Cohesion: 0.40
Nodes (3): intercept_sends(), wrap(), send()

### Community 290 - "test_any_exception_from_the_real_probe_is_a_reason"
Cohesion: 0.29
Nodes (5): assert_refused_naming(), run_gate_green(), test_any_exception_from_collect_environment_is_a_reason(), broken(), test_any_exception_from_the_real_probe_is_a_reason()

### Community 292 - "Phát hiện"
Cohesion: 0.25
Nodes (8): Báo cáo re-review độc lập SP3-0 vòng 3, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 2, R3-01 · P1 · Restore khi mất policy sống chưa bảo toàn thu hồi skill, R3-02 · P1 · Restore kho chính có thể tái áp activation từ grant của đời kho cũ, R3-03 · P2 · Ca full ref đang ghim đúng bản head nên bỏ lọt lỗi, R3-04 · P2 · Contract ReadAck skill chưa chốt digest bắt buộc

### Community 293 - "5. Phân loại lỗi, redaction và quy tắc stop/cleanup"
Cohesion: 0.50
Nodes (4): 5. Phân loại lỗi, redaction và quy tắc stop/cleanup, Kiểm soát rò rỉ dữ liệu trong evidence, Mã trạng thái và stage lỗi chuẩn, Quy trình dừng và cleanup sau mỗi lần thử

### Community 294 - "GIT_CONFIG_COUNT"
Cohesion: 0.54
Nodes (8): GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0, env, env, env, env, env

### Community 295 - "inc4_crash_child.py"
Cohesion: 0.27
Nodes (5): main(), _mark(), _process_start(), _run_doctor_fix_offline(), _on_ready()

### Community 296 - "assert_not_skill_or_internal_target"
Cohesion: 0.09
Nodes (16): 1. Bảng kiểm 11 Lens (`skills/review-lens/SKILL.md`), 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1, 3. Yêu cầu dành cho Reviewer độc lập, SP3-0 Pre-Review Note (11-Lens Check), F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống (§8.8), _check_q25(), assert_not_skill_or_internal_target(), _collapse_path_tokens() (+8 more)

### Community 297 - "RiskLevel"
Cohesion: 0.05
Nodes (48): 1. Chế độ chạy, 3. Thao tác sửa an toàn, 4. Chạy nền, 5. Xử lý sự cố, 6. Bằng chứng nghiệm thu, Runbook · `brain doctor`, Bản đồ file và hợp đồng dùng chung, Global Constraints (+40 more)

### Community 298 - "Bàn giao SP1 đợt 1: nền tảng storage"
Cohesion: 0.29
Nodes (7): Bàn giao SP1 đợt 1: nền tảng storage, Bảng crash và các tình huống storage, Bằng chứng và tiếp tục, C01–C08 sau remediation, Các giới hạn phải giữ khi đóng, Môi trường và receipt, Phạm vi

### Community 300 - "Review trước triển khai · SP1 đợt 2"
Cohesion: 0.50
Nodes (4): Lượt 1, Lượt 2 và kết luận, Review trước triển khai · SP1 đợt 2, Đối chiếu phạm vi

### Community 301 - "Báo cáo re-review độc lập SP3-0 vòng 4"
Cohesion: 0.67
Nodes (3): Báo cáo re-review độc lập SP3-0 vòng 4, Bằng chứng và giới hạn, Phạm vi và kết quả vòng 3

### Community 302 - "_bootstrap_wiring.py"
Cohesion: 0.06
Nodes (16): AdapterBootstrapPlanner, create_bootstrap_proposal(), _validate_abs_path(), TargetBasePrecondition, make_default_bootstrap_handler(), PolicyHarnessProfileValidator, BootstrapPlannerPort, HarnessProfileValidatorPort (+8 more)

### Community 304 - "windows"
Cohesion: 0.29
Nodes (7): run, windows, shell, defaults, if, runs-on, timeout-minutes

### Community 305 - "Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài"
Cohesion: 0.50
Nodes (3): Ghi chú, Kết luận, Review lượt 2 · Plan SP1 đợt 2 sau phản hồi review ngoài

### Community 306 - "test_cli_init_and_authority.py"
Cohesion: 0.13
Nodes (13): _error_code(), _init(), _operator_call(), _signer_reset_rows(), _ssh_enrollment(), test_brain_init_bootstraps_store_tls_cli_principal_and_tofu_signer(), test_brain_init_refuses_an_existing_store_without_touching_bytes(), test_brain_init_routes_to_the_isolated_init_entry() (+5 more)

### Community 308 - ".transact"
Cohesion: 0.17
Nodes (5): guarded(), __getattr__(), read(), after_start(), wrapped()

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

### Community 317 - "test_approval_verifiers.py"
Cohesion: 0.04
Nodes (54): _invalid(), _Reader, _sk_flags(), SshSigVerifier, _unauthenticated(), _invalid(), WebAuthnApprovalVerifier, WebAuthnResult (+46 more)

### Community 318 - "Fix Note · Review độc lập SP3-0 (F1–F6)"
Cohesion: 0.33
Nodes (6): F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11, F4 · P2 · Hình dạng wire khi tắt `manual_submission` (§8.11), F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc, F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn, Fix Note · Review độc lập SP3-0 (F1–F6), Kiểm tra phần mới sửa & trạng thái đồng bộ SP2-5

### Community 319 - "Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7"
Cohesion: 0.40
Nodes (4): Finding mới, Kết luận, Review lượt 3 · Plan SP1 đợt 2 sau phản hồi N1–N7, Đối chiếu nhanh N1–N7

### Community 320 - "Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3"
Cohesion: 0.40
Nodes (4): Finding, Ghi chú, Kết luận, Review vòng 4 · Plan SP1 đợt 2 sau phản hồi R1–R3

### Community 321 - "Review vòng 5 (đóng) · Plan SP1 đợt 2"
Cohesion: 0.40
Nodes (4): Finding còn lại, Kết luận, Review vòng 5 (đóng) · Plan SP1 đợt 2, Tổng kết các vòng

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

### Community 332 - "Báo cáo re-review độc lập SP3-0 vòng 7"
Cohesion: 0.33
Nodes (6): Báo cáo re-review độc lập SP3-0 vòng 7, Giới hạn, Phát hiện, Phạm vi và xác minh, R7-01 · P2 · Fixture gán đổi epoch cho thao tác restore riêng policy, R7-02 · P2 · Oracle không đọc CAS mâu thuẫn với việc dựng handoff L0

### Community 333 - "_arm_cancel_on_delivery"
Cohesion: 0.70
Nodes (5): _arm_cancel_on_delivery(), _pause_once_for_cancel(), _wrapped_done(), _wrapped_set_exception(), _wrapped_set_result()

### Community 334 - "ShardRunner"
Cohesion: 0.07
Nodes (39): budget_reason(), Call, _dispatch_raw_io_audit(), _extract_nt_object_name(), _extract_usefixtures_names(), FakeClock, _junit_for_shard(), _pytest_calls() (+31 more)

### Community 335 - "os/clock.py"
Cohesion: 0.24
Nodes (4): Task 4: Quyền owner-only và đồng hồ, SystemClock, SystemMonotonicClock, test_system_monotonic_clock_resolves_sub_millisecond()

### Community 339 - "Báo cáo re-review độc lập SP3-0 vòng 6"
Cohesion: 0.40
Nodes (5): Báo cáo re-review độc lập SP3-0 vòng 6, Bằng chứng và giới hạn, Phát hiện, Phạm vi và kết quả vòng 5, R6-01 · P2 · Fixture replay DR chưa khớp request và response MCP

### Community 340 - "Kết quả O11a qua OpenRouter"
Cohesion: 0.29
Nodes (6): Kết quả chấm cuối O11a/b, Kết quả O11a qua OpenRouter, Kết quả O11a sau nhắc và thay môi trường O11b, Lượt làm rõ M3 và chẩn đoán Codex, O11a/b · Receipt review ngày 05/12/2026, Đính chính cấu hình Claude Code

### Community 342 - "test_lock.py"
Cohesion: 0.32
Nodes (8): _release(), observed(), checked(), digest(), main(), selected_paths(), snapshot(), visit()

### Community 343 - "sqlite3"
Cohesion: 0.01
Nodes (116): Kernel daemon, offline migrate và đường request (SP1 đợt 2, Task 8.1–8.2), unknown_recipient_profile(), RetentionClass, IdempotencyRow, SendAttemptState, _invalid(), should_open_new_segment(), ContinuityCommitOutcome (+108 more)

### Community 349 - "enqueue_job"
Cohesion: 0.03
Nodes (69): Hợp đồng dùng chung xuyên suốt `SP2-1`..`SP2-5`, UsageRecord, WorkerCommand, WorkerCompleted, WorkerFailed, WorkerUsage, JobContext, JobExecutor (+61 more)

### Community 350 - "WorkspaceBinding"
Cohesion: 0.08
Nodes (10): _revoke_active_cli_credentials(), BootstrapAuthorization, WorkspaceBinding, SnapshotDescriptor, SnapshotObservation, test_snapshot_descriptor_one_of_and_dirty_digest_changes_digest(), test_snapshot_observation_available_iff_descriptor(), _snapshot_ref() (+2 more)

### Community 370 - "test_windows_m1_workflow_fallback_selector_behavior"
Cohesion: 0.40
Nodes (3): test_windows_m1_workflow_fallback_selector_behavior(), _git(), _run_case()

### Community 380 - "SP3-0 · Fix note sau review toàn bộ SP3"
Cohesion: 0.40
Nodes (4): F6 · Receipt khi đọc skill, Rà mã sản phẩm SP3-1, Rà độc lập gói A, SP3-0 · Fix note sau review toàn bộ SP3

### Community 382 - "KernelPrivacyScanner"
Cohesion: 0.12
Nodes (7): KernelPrivacyScanner, _mask_fs_paths(), _reject_nonfinite(), PrivacyCanaryProbeResult, _RecordingPrivacyScanner, test_doctor_privacy_canary_channels_and_rescan_no_secret_leak(), check_canary_channels()

### Community 386 - "serve_config_path"
Cohesion: 0.08
Nodes (16): child(), filtered(), observe(), _positive(), serve_config_path(), _cli_main(), main(), _mark() (+8 more)

### Community 404 - "Báo cáo re-review độc lập SP3-0 vòng 8"
Cohesion: 0.50
Nodes (4): Báo cáo re-review độc lập SP3-0 vòng 8, Kiểm tra đã chạy, Kết quả, Phạm vi

### Community 408 - "process_started_at_for_pid"
Cohesion: 0.06
Nodes (28): _mock_lookup(), test_utc_now_z_aligned_with_process_creation_clock_and_sub_millisecond_progression(), _holders_on_third(), test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline(), _gated_lookup(), _lookup_future_for_tid(), _orig_worker(), _recording_write_json() (+20 more)

## Knowledge Gaps
- **1 isolated node(s):** `super-brain2`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 5941 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **89 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `BrainError` connect `BrainError` to `Scope`, `_outbox_seq.py`, `handoff_service.py`, `FakeClock`, `fake_link`, `KindRegistry`, `test_kernel_daemon.py`, `CallResult`, `backup.py`, `ApplyJournal`, `ApprovalMessage`, `os_adapters`, `test_i4_r4_remediation.py`, `open_runtime`, `KindRegistry`, `verify_admitted_store_pair`, `Migration`, `test_sp2_store_v7_migration.py`, `test_windows_r18_f4_executor_post_harden_and_post_move_rechecks`, `ResourceDigest`, `approvals.py`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_ro_db`, `test_layout.py`, `normalize_call`, `PolicyStore`, `ports/skills.py`, `FakeClock`, `parametrize`, `JobService`, `inc2_native.py`, `os`, `PolicyAuthorityMixin`, `test_signer_and_layer2_authority.py`, `KernelRecord`, `run_gate`, `Path`, `FixtureKernelDomain`, `KernelTx`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `test_kernel_native_receipt_contract.py`, `_doctor_reader.py`, `test_restore.py`, `privacy.py`, `DaemonDoctorRunner`, `ErrorCode`, `JsonValue`, `test_t8_review_p01_r3_spellings.py`, `_hook_adapter_bridge.py`, `JobRecord`, `PrivacyFilter`, `._open_registered`, `test_capture_ack_and_crash_matrix.py`, `OwnerLoop`, `test_cas.py`, `test_i4_vanished_entry_walk.py`, `merger.py`, `SkillRef`, `pytest`, `test_durable.py`, `test_t8_review_w01_canonical_reuse.py`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `StagedKernelStore`, `_server_http.py`, `_future_notify.py`, `permissions.py`, `WriterLease`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `schema.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `kernel_schema.py`, `test_loopback_frames.py`, `test_remediation_i2_t3_lineage.py`, `test_apply_backup_mode.py`, `Path`, `_doctor_storage_probes.py`, `NativeHostReceipt`, `test_capture_envelope_and_privacy.py`, `.at`, `harness/__init__.py`, `test_kernel_privacy.py`, `SkillRevisionView`, `_doctor_fix.py`, `test_runtime.py`, `_policy_mutations.py`, `LoopbackServer`, `_skills_delivery.py`, `_policy_accounting.py`, `test_remediation_c08_r6_root_itself.py`, `OutboxSpool`, `_policy_layer2.py`, `_policy_approvals.py`, `test_remediation_c02_r6_restore_marker.py`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `create_store_backup`, `contextlib`, `test_i4_r8_blob_verify_transient.py`, `test_writable_shim_observes_commit_unknown_before_release`, `_policy_grants.py`, `digest_tree`, `_AdmittedOwnerSession`, `_log_rotate.py`, `test_t8_review_w01_private_equivalence.py`, `_daemon_health.py`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `inc2_child.py`, `.reconcile_skill_blocks`, `test_remediation_c04_cas_shard_boundary.py`, `test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches`, `ContinuityStorePort`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `owner_entry.py`, `make_operator_executor`, `AuthGate`, `_doctor_fix_wiring.py`, `bootstrap_templates.py`, `test_reconcile_journals_r21_case93_case107_and_trust_reset`, `test_outbox_r9_ack_cursor_bounds.py`, `inc3_i34_crash_child.py`, `FakeMonotonicClock`, `ReviewWebServer`, `test_i4_a1_a2_job_lifecycle.py`, `test_native_hook_config_schema.py`, `inc3_crash_cases.py`, `Path`, `Path`, `SkillService`, `collect`, `CaptureDoctorSnapshot`, `_NonOwnerParentPermissions`, `test_remediation_i2_t5.py`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `doctor_probes_sp2.py`, `test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations`, `serve`, `open_cloned_runtime`, `test_kinds.py`, `AsyncThunkNotifier`, `Counter`, `LineageRef`, `JsonValue`, `FakeClock`, `_patch_doctor_enqueue_busy`, `KernelBridge`, `test_t8_closure_wire.py`, `test_remediation_c04_r6_backup_container_perms.py`, `_continuity_schema.py`, `physical_fs.py`, `test_i4_r7_remediation.py`, `PolicySessionMixin`, `SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts`, `durable.py`, `os/workspaces.py`, `test_hook_deadline_gap.py`, `core/errors.py`, `LedgerEntry`, `test_remediation_c05_shard_parent_sync.py`, `map_os_error`, `Path`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `sp2_crash_child.py`, `test_t8_closure_prequeue.py`, `_tls_identity.py`, `test_profile_requires_exact_owner_only_paths_and_types`, `.at`, `application/maintenance.py`, `WindowsPublisher`, `inc4_crash_child.py`, `assert_not_skill_or_internal_target`, `RiskLevel`, `_bootstrap_wiring.py`, `.transact`, `test_t8_closure_privacy_r5_paths.py`, `test_approval_verifiers.py`, `_transact`, `_decode_legacy_missing_hold`, `sqlite3`, `enqueue_job`, `WorkspaceBinding`, `KernelPrivacyScanner`, `serve_config_path`?**
  _High betweenness centrality (0.249) - this node is a cross-community bridge._
- **Are the 953 inferred relationships involving `BrainError` (e.g. with `Đã hoàn thiện trong kernel SP1 đợt 2` and `Fix notes theo chuẩn `review-lens` cho toàn bộ 12 phát hiện`) actually correct?**
  _`BrainError` has 953 INFERRED edges - model-reasoned connections that need verification._
- **What connects `super-brain2` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Scope` be split into smaller, more focused modules?**
  _Cohesion score 0.027420470262793914 - nodes in this community are weakly interconnected._
- **Why does `ErrorCode` connect `ErrorCode` to `Scope`, `_outbox_seq.py`, `handoff_service.py`, `FakeClock`, `fake_link`, `KindRegistry`, `test_kernel_daemon.py`, `CallResult`, `backup.py`, `ApplyJournal`, `ApprovalMessage`, `os_adapters`, `test_i4_r4_remediation.py`, `open_runtime`, `KindRegistry`, `verify_admitted_store_pair`, `Migration`, `test_sp2_store_v7_migration.py`, `ResourceDigest`, `approvals.py`, `os_adapters`, `test_i4_owner_thread_remediation.py`, `_ro_db`, `BrainError`, `test_layout.py`, `normalize_call`, `PolicyStore`, `ports/skills.py`, `TransportTemplate`, `FakeClock`, `JobService`, `os`, `PolicyAuthorityMixin`, `test_signer_and_layer2_authority.py`, `Path`, `FixtureKernelDomain`, `KernelTx`, `test_killed_epoch_recovery_marks_unknown_first_requeues_once_and_is_idempotent`, `_doctor_reader.py`, `test_restore.py`, `privacy.py`, `DaemonDoctorRunner`, `JsonValue`, `test_t8_review_p01_r3_spellings.py`, `_hook_adapter_bridge.py`, `reopen_kernel_job_runtime`, `JobRecord`, `PrivacyFilter`, `test_capture_ack_and_crash_matrix.py`, `OwnerLoop`, `test_cas.py`, `test_i4_vanished_entry_walk.py`, `merger.py`, `SkillRef`, `test_kernel_receipts.py`, `pytest`, `test_durable.py`, `test_t8_review_w01_canonical_reuse.py`, `test_sp2_5_production_wiring.py`, `test_i4_r7_leased_payload_settlement.py`, `StagedKernelStore`, `_server_http.py`, `test_i2_close_01_transport_stdio.py`, `_future_notify.py`, `permissions.py`, `WriterLease`, `test_owner_driver_non_release_error_quiesced_and_timeout_logging`, `schema.py`, `test_real_collector_checkpoints_the_attempted_wire_sample_when_transport_raises`, `Runtime`, `kernel_schema.py`, `test_loopback_frames.py`, `test_remediation_i2_t3_lineage.py`, `test_apply_backup_mode.py`, `Path`, `NativeHostReceipt`, `test_capture_envelope_and_privacy.py`, `.at`, `harness/__init__.py`, `test_kernel_privacy.py`, `_doctor_fix.py`, `test_runtime.py`, `_policy_mutations.py`, `LoopbackServer`, `_skills_delivery.py`, `_policy_accounting.py`, `_ArbiterTestSession`, `test_remediation_c08_r6_root_itself.py`, `OutboxSpool`, `_policy_layer2.py`, `_policy_approvals.py`, `test_remediation_c02_r6_restore_marker.py`, `test_outbox_durability_and_limits.py`, `PermissionGuard`, `create_store_backup`, `contextlib`, `test_i4_r8_blob_verify_transient.py`, `test_writable_shim_observes_commit_unknown_before_release`, `_policy_grants.py`, `digest_tree`, `_AdmittedOwnerSession`, `_log_rotate.py`, `test_t8_review_w01_private_equivalence.py`, `_daemon_health.py`, `test_remediation_i2_t4a.py`, `storage/skills.py`, `test_outbox_r8_migration_and_limits.py`, `PolicySkillMixin`, `test_remediation_c04_cas_shard_boundary.py`, `ContinuityStorePort`, `crash_cases.py`, `test_i4_r8_doctor_integrity_settle.py`, `owner_entry.py`, `AuthGate`, `_doctor_fix_wiring.py`, `bootstrap_templates.py`, `test_reconcile_journals_r21_case93_case107_and_trust_reset`, `test_outbox_r9_ack_cursor_bounds.py`, `inc3_i34_crash_child.py`, `FakeMonotonicClock`, `ReviewWebServer`, `test_i4_a1_a2_job_lifecycle.py`, `test_native_hook_config_schema.py`, `inc3_crash_cases.py`, `Path`, `CaptureDoctorSnapshot`, `_NonOwnerParentPermissions`, `test_remediation_i2_t5.py`, `test_r04_offline_restore_approval_file_link_acl_missing_and_online_unsafe_backup_paths`, `doctor_probes_sp2.py`, `open_cloned_runtime`, `test_kinds.py`, `AsyncThunkNotifier`, `Counter`, `LineageRef`, `JsonValue`, `FakeClock`, `_patch_doctor_enqueue_busy`, `test_r05_cli_rejects_approval_file_on_list_show_and_enforces_owner_json_guards`, `KernelBridge`, `test_t8_closure_wire.py`, `_continuity_schema.py`, `physical_fs.py`, `test_i4_r7_remediation.py`, `PolicySessionMixin`, `SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts`, `durable.py`, `os/workspaces.py`, `test_hook_deadline_gap.py`, `core/errors.py`, `LedgerEntry`, `test_remediation_c05_shard_parent_sync.py`, `test_benchmark_owner_config_is_readable_when_default_temp_has_takeover_access`, `map_os_error`, `Path`, `test_a_retry_in_a_new_process_syncs_cas_before_the_ref`, `sp2_crash_child.py`, `test_t8_closure_prequeue.py`, `_tls_identity.py`, `test_profile_requires_exact_owner_only_paths_and_types`, `main.py`, `.at`, `application/maintenance.py`, `WindowsPublisher`, `inc4_crash_child.py`, `assert_not_skill_or_internal_target`, `RiskLevel`, `_bootstrap_wiring.py`, `test_t8_closure_privacy_r5_paths.py`, `test_approval_verifiers.py`, `_decode_legacy_missing_hold`, `sqlite3`, `enqueue_job`, `WorkspaceBinding`, `serve_config_path`, `process_started_at_for_pid`?**
  _High betweenness centrality (0.105) - this node is a cross-community bridge._
- **Are the 1278 inferred relationships involving `ErrorCode` (e.g. with `Finding SP2-V10-02 (P2): Toàn vẹn từng dòng log khi append ghi ngắn hoặc lỗi giữa chừng (`physical_fs.py`, `hook_entry.py`, `test_capture_envelope_and_privacy.py`)` and `Global Constraints`) actually correct?**
  _`ErrorCode` has 1278 INFERRED edges - model-reasoned connections that need verification._
- **Should `_outbox_seq.py` be split into smaller, more focused modules?**
  _Cohesion score 0.048 - nodes in this community are weakly interconnected._