# SP3-6 Codex Round 2 Remediation — 3-Part Fix Notes & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan`.

---

## Critical Findings

### Critical #1 (C1) — DR Reconcile Snapshot Pinning & Atomic Commit Verification

1. **Invariant.** Disaster-recovery unlock approval must bind to the exact live data store identity, restore epoch, and complete snapshot ref/digest set verified inside the committing authority transaction.
2. **Sibling sweep.**
   - Updated `read_live_store_snapshot_details`, `_same_db_path`, and `_resolve_epoch_from_store_dir` (`src/superbrain/storage/_policy_skills_schema.py`): enforces `expected_store_db` path pinning (`os.path.samefile` / resolved equality) for `Store`, `Path`, and `sqlite3.Connection` callers, rejects `sqlite3.Connection` with `store.in_transaction` (`ErrorCode.REVISION_CONFLICT`), and fails closed on `:memory:` or non-live `brain.db` copies (`ErrorCode.IDENTITY_MISMATCH`).
   - Updated `PolicySkillMixin.reconcile_skill_blocks` (`src/superbrain/storage/_policy_skills.py`): passes `expected_db_path = getattr(getattr(self, "_root", None), "store_db", None)` and re-reads `(tx_epoch, tx_refs, tx_digests)` inside `with self._authority_tx() as db:` immediately before `apply_reconcile_skill_blocks_in_tx`, aborting with `ErrorCode.REVISION_CONFLICT` if the live store snapshot changed before commit.
   - Checked `Store.reconcile_policy` (`src/superbrain/storage/store.py`) and `SkillRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_restore.py`): both read `DataRoot.store_db` / staged `DataRoot` directly with no caller-supplied backup path bypass.
   - Checked accounting DR locks (`src/superbrain/storage/_policy_accounting.py`): independent `accounting_locks` path with no unpinned external store snapshot argument.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Revocations, quarantine intents/rows, lock unlock, and `policy_revision` commit in one `_authority_tx()`. |
| 2. Restore, rollback and migration rewind state | fixed here | Backup copies carrying the same `store_id` are rejected (`IDENTITY_MISMATCH`); only live `brain.db` at live `restore_epoch` can unlock. |
| 3. Old binaries, old data, version fences | holds | Reads `schema_version` from `meta` / `Store` and enforces v12/v9 `restore_epoch.json` resolution. |
| 4. Every path to the same invariant | fixed here | `Store`, `Path`, and `sqlite3.Connection` branches all share `read_live_store_snapshot_details` with `expected_store_db` pinning. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Rejects pre-opened `in_transaction` connections and re-reads live store snapshot inside `_authority_tx()` before commit. |
| 6. Authority, identity and scope | fixed here | Prevents approving unlock against a stale snapshot or backup file sharing `store_id`. |
| 7. Fail closed at limits and on the unknown | fixed here | `:memory:`, missing `meta`, missing `restore_epoch`, wrong path, and open tx all fail closed. |
| 8. What actually left, and to whom | holds | Skill serving stays blocked while DR lock remains `locked`. |
| 9. The world outside the daemon | fixed here | External backup files or unpinned connections cannot spoof the live `brain.db` path. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` tests backup `Path`, backup `Connection`, open `BEGIN` tx, and live mid-tx store mutation (`REVISION_CONFLICT`, DR lock stays locked) before unlock. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 atomic DR reconcile contract. |

---

### Critical #2 (I4) — Full Revision Epoch Identity in Lineage Persistence & Egress Resolution

1. **Invariant.** Durable provenance records and egress restriction checks must preserve and require the complete revision identity of every artifact source across restores and projections.
2. **Sibling sweep.**
   - Updated `source_meta` (`src/superbrain/application/_lineage_delivery.py`) to include `source_revision_epoch` when present on `LineageRef.source.revision_epoch`.
   - Updated `EntryKind` (`src/superbrain/storage/kinds.py`) with `optional: frozenset[str]` and `KERNEL_WORKSPACE_KINDS` (`src/superbrain/storage/kernel_schema.py`) so `lineage.task_source_added` and `lineage.field_source_added` accept optional/nullable `source_revision_epoch` while preserving backward compatibility with historical ledger entries.
   - Updated `TaskLineageProjection`, `FieldLineageProjection` (`src/superbrain/storage/_workspace_projections.py`), `_SOURCE_COLUMNS`, `_SOURCE_KEYS`, `_source_values`, and `_lineage_ref` (`src/superbrain/storage/workspaces.py`) to store and decode `source_revision_epoch` (using `-1` sentinel for historical epoch-less rows -> `None`).
   - Updated `StoreSourceRestrictions._skill_resolves` (`src/superbrain/storage/workspaces.py`) and `SkillQueryMixin.resolve_skill_source_for_egress` (`src/superbrain/storage/_skill_queries.py`) to fail closed whenever `ref.source.revision_epoch is None`, check DR lock against `live_restore_epoch`, and query `(skill_id, revision_epoch, revision, digest)` strictly.
   - Checked `handoff`, `lesson`, and `snapshot` source resolvers in `StoreSourceRestrictions`: `handoff` already enforces epoch/revision/digest; `lesson`/`snapshot` have no cross-epoch skill revision reuse.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Task/field lineage entries and projections commit in the same `KernelTx`. |
| 2. Restore, rollback and migration rewind state | fixed here | Post-restore skills with same `(id, revision, digest)` at a new `revision_epoch` remain distinct from lost-epoch sources. |
| 3. Old binaries, old data, version fences | fixed here | `EntryKind.optional` + `DEFAULT -1` keep historical ledger replay intact while epoch-less skill refs fail closed on egress. |
| 4. Every path to the same invariant | fixed here | Both `TaskLineageProjection`, `FieldLineageProjection`, projection rebuild, `StoreSourceRestrictions._skill_resolves`, and `SkillStore.resolve_skill_source_for_egress` carry and enforce `revision_epoch`. |
| 5. Concurrency, shutdown and cutoffs | holds | Ledger sequence and projections are transactional. |
| 6. Authority, identity and scope | fixed here | Owner, scope, revocation, quarantine, and `revision_epoch` are all verified before egress. |
| 7. Fail closed at limits and on the unknown | fixed here | `revision_epoch is None` or DR lock active returns restricted/unresolvable (`False`). |
| 8. What actually left, and to whom | fixed here | Egress cannot clear when an ancestor ref from a lost epoch matches a newer epoch by `(id, revision, digest)` alone. |
| 9. The world outside the daemon | holds | Protects outbound provider egress decisions in review/capture pipelines. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` tests unlocked DR positive twin (`exact_ep_dr`), `epochless_dr`, and `wrong_ep_dr`; `tests/integration/test_sp3_skill_submission.py` verifies transitive lineage epoch preservation. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §1 R2 epoch identity rules. |

---

## Important Findings

### Important #1 (C2) — Zero Durable Mutations Before Privacy Approval on Episode/Skill Submission

1. **Invariant.** Any request rejected by privacy validation must terminate before initiating any persistent store, policy, or content-addressed mutation.
2. **Sibling sweep.**
   - Reordered `_prepare_submit_episode` (`src/superbrain/application/_handoff_prepare.py`) so `apply_skill_privacy_op`, evidence/agent-notes privacy validation, and strict UTF-8 attachment checks all complete BEFORE calling `self._handoffs.bind_session_for_episode(...)` (on both skill and non-skill branches).
   - Checked `src/superbrain/storage/sessions.py::bind_session_for_episode` and `src/superbrain/application/skills.py`: no other pre-TX SQLite/policy/CAS writes precede privacy inspection in `submit_episode`, `prepare_task`, or `record_outcome`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | `bind_session_for_episode` (`policy.db` + `brain.db`) runs only after all privacy and validation checks pass. |
| 2. Restore, rollback and migration rewind state | holds | Rejected calls leave zero rows in `policy.db` (`session_ref_bindings`), `brain.db` (`sessions`, `episodes`), and CAS. |
| 3. Old binaries, old data, version fences | holds | Wire protocol and schema unchanged. |
| 4. Every path to the same invariant | fixed here | Covers both `skill_draft`/`skill_patch` and standard `submit_episode` paths, fresh and existing sessions. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure validation precedes any DB write transaction. |
| 6. Authority, identity and scope | holds | Session binding remains scoped to authenticated principal and workspace. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-UTF-8 attachment or secret in capability/resource name fails `INVALID_INPUT` with zero side effects. |
| 8. What actually left, and to whom | fixed here | No session metadata or secret-bearing payload is persisted on privacy denial. |
| 9. The world outside the daemon | not applicable | Daemon storage boundary only. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` checks `session_ref_bindings` in `policy.db`, `sessions`/`episodes` in `brain.db`, and CAS blobs before/after 3 failing fresh-session cases. |
| 11. The document agrees with itself | holds | Matches privacy P1–P5 zero-mutation commitment. |

---

### Important #2 (I1/I2) — Unified Repo Policy Enforcement Across Online Activation and Recovery

1. **Invariant.** Every path that promotes or recovers a pending revision to active head must verify the same current repository policy and ownership rules before consuming approval or mutating state.
2. **Sibling sweep.**
   - Extracted `_is_project_repo_policy_active(policy, rev)` (`src/superbrain/application/_skills_activate.py`) checking `rpol.owner_id == rev.owner_id and bool(rpol.manual_submission_enabled)` for `SkillScope.PROJECT`, and called it in both `activate_skill_op` (prior to `consume_approval_and_open_skill_activation_grant`) and `reconcile_pending_activations_op` (before completing un-applied grants).
   - Checked `submit_episode` skill submission gate (`_handoff_prepare.py`) and `OperatorService`: submission already checks `manual_submission_enabled`; `OperatorService` delegates activation to `SkillService.activate_skill` -> `activate_skill_op`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Policy gate runs before `consume_approval_and_open_skill_activation_grant` and is re-checked in recovery before head flip. |
| 2. Restore, rollback and migration rewind state | holds | Post-restore `policy.snapshot().repo_policies` is honored identically across live activation and recovery. |
| 3. Old binaries, old data, version fences | holds | Uses existing `repo_policies` policy table. |
| 4. Every path to the same invariant | fixed here | Direct `activate_skill_op`, `OperatorService` `/approve`, and `reconcile_pending_activations_op` all share `_is_project_repo_policy_active`. |
| 5. Concurrency, shutdown and cutoffs | holds | Re-evaluated against live policy snapshot at each phase. |
| 6. Authority, identity and scope | fixed here | Disabling `manual_submission_enabled` blocks activation without consuming the approval nonce. |
| 7. Fail closed at limits and on the unknown | holds | Missing `repo_policies` row or `manual_submission_enabled=False` raises `CAPABILITY_UNAVAILABLE` (live) or closes grant `invalidated_by_fence` (recovery). |
| 8. What actually left, and to whom | holds | Blocked pending revisions never enter active serving heads. |
| 9. The world outside the daemon | not applicable | Internal store/policy boundary. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies disabling `manual_submission_enabled` fails `CAPABILITY_UNAVAILABLE` without consuming nonce and re-enabling succeeds with the same approval. |
| 11. The document agrees with itself | holds | Synchronized in `docs/design/sp3-restore-and-crash-matrix.md` §3 and `docs/design/sp1-crash-table.md`. |

---

### Important #3 (`reject_skill_op`) — Durable Grant & Crash Recovery for Proposal Rejection

1. **Invariant.** Consuming an approval for a pending decision across two stores must durably record an intent before modifying the target store so restart recovery completes or retires the decision exactly once.
2. **Sibling sweep.**
   - Updated `reject_skill_op` (`src/superbrain/application/_skills_activate.py`) to atomically consume `ApprovalAction.REJECT` and open a `skill_activation_grants` row with `intent_id=f"reject:{new_id()}"` via `consume_approval_and_open_skill_activation_grant`, call `skills.reject_pending_revision(..., intent_id=...)` (which records `applied_intents` via `reject_pending_in_tx` in `src/superbrain/storage/_skill_ops.py` & `src/superbrain/storage/skills.py`), and end the grant (`reason="committed"`).
   - Added `_reconcile_reject_grant` inside `reconcile_pending_activations_op` (`src/superbrain/application/_skills_activate.py`): finishes pending rejections when `trust_generation`, `restore_epoch`, and `signer` still match (`end_reason="reconciled"`), ends already-committed same-epoch grants (`is_intent_applied` + `REJECTED`) idempotently, and retires stale/conflicted grants (`"invalidated_by_fence"` / `"base_head_conflict"`).
   - Checked `activate_skill_op` and `OperatorService`: `activate_skill_op` already uses the symmetric atomic grant pattern.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Crash between `policy.db` grant open and `brain.db` reject commit is recovered deterministically by `_reconcile_reject_grant`. |
| 2. Restore, rollback and migration rewind state | fixed here | Post-crash `restore_store` bumps `restore_epoch`; `g_epoch != live_epoch` retires the stale reject grant (`invalidated_by_fence`) without re-rejecting. |
| 3. Old binaries, old data, version fences | holds | Reuses policy v9 `skill_activation_grants` and store v12 `applied_intents` with `reject:` prefix. |
| 4. Every path to the same invariant | fixed here | `reject_skill_op` and `reconcile_pending_activations_op` share `reject_pending_revision(..., intent_id=...)` and `applied_intents` idempotency. |
| 5. Concurrency, shutdown and cutoffs | holds | `reject_pending_in_tx` validates `PENDING_APPROVAL` atomically inside `Store.transaction()`. |
| 6. Authority, identity and scope | fixed here | Recovery re-verifies `trust_generation`, `restore_epoch`, and active `signer_id` before completing rejection. |
| 7. Fail closed at limits and on the unknown | holds | Concurrent activation/rejection conflict closes grant as `base_head_conflict`. |
| 8. What actually left, and to whom | holds | Rejected revision never becomes active. |
| 9. The world outside the daemon | not applicable | Dual-SQLite crash recovery only. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` opens an active `reject:...` grant with `PENDING_APPROVAL` revision, runs `reconcile_pending_activations()`, and asserts `SkillStatus.REJECTED` and `end_reason == "reconciled"`. |
| 11. The document agrees with itself | fixed here | Documented `reject:...` grant flow in `docs/design/sp3-restore-and-crash-matrix.md:42`. |

---

### Important #4 (I6) — Deterministic Ordering on Restore Pin/Loss No-Op Comparison

1. **Invariant.** Restore staging must leave database bytes untouched whenever the target pin and pin-loss row sets equal the staged snapshot regardless of SQLite row storage order.
2. **Sibling sweep.**
   - Updated `SkillRestoreStageHook.on_stage_store` and `_compute_target_stage_rows` (`src/superbrain/storage/_skill_restore.py`): adds explicit `ORDER BY` clauses on `skill_pins` (`repo_id, family_id`) and `skill_pin_losses` (`repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision, lost_digest`) plus canonical Python sorting on both `staged_*` and `target_*` lists before equality comparison.
   - Checked `SkillPolicyRestoreStageHook` and `carry_forward_skill_policy_from_live` (`_policy_skills_schema.py`): policy restore operates on a freshly staged `policy.db`, and `query_skill_revocations` / `query_dr_locks` use explicit `ORDER BY`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | No write transaction opens when sorted `staged_* == target_*`. |
| 2. Restore, rollback and migration rewind state | fixed here | Reordered `skill_pins` or `skill_pin_losses` in snapshots produce zero spurious `DELETE`/`INSERT` writes. |
| 3. Old binaries, old data, version fences | holds | Standard SQLite queries on v12 tables. |
| 4. Every path to the same invariant | fixed here | Both `staged_db` reads, `live_db` reads, and computed target lists share identical total sort keys. |
| 5. Concurrency, shutdown and cutoffs | holds | Runs under exclusive maintenance lease. |
| 6. Authority, identity and scope | holds | Preserves every pin and pin-loss field intact. |
| 7. Fail closed at limits and on the unknown | holds | Any single row difference triggers full atomic replacement. |
| 8. What actually left, and to whom | holds | Restored snapshot SHA-256 stays identical on equivalent restores. |
| 9. The world outside the daemon | not applicable | Offline restore staging. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` inserts `fam-b` before `fam-a` in `stage_db` and asserts `stage_db.total_changes == before_chg` when target rows match in canonical order. |
| 11. The document agrees with itself | holds | Matches SP1/SP3 restore idempotency invariants. |

---

### Important #5 (I7) — Checkout Authorization for Modern & Legacy `record_outcome` / `submit_episode` Replay

1. **Invariant.** Replay of a checkout-scoped stored outcome must verify the originating checkout identity from durable provenance and fail closed as `NOT_FOUND` whenever that checkout cannot be recovered or is no longer authorized, regardless of caller-supplied scope granularity.
2. **Sibling sweep.**
   - Added `_resolve_legacy_outcome_checkout` (`src/superbrain/storage/_skill_usage_store.py`, positioned below `SkillUsageMixin.query_usage_breakdown` so `query_usage_breakdown` stays on `SkillUsageMixin`): for legacy `skill_submission_outcomes` rows lacking `_checkout_id` in `payload_json`, resolves `checkout_id` via `skill_usage(outcome_id)` -> `deliveries`/`skill_deliveries(delivery_id)` -> `tasks(task_id)`, returning a checkout only when uniquely resolved (`len == 1`), otherwise `None`.
   - Added shared `authorize_stored_outcome_scope` (`src/superbrain/application/_skills_usage.py`) and wired both `render_outcome_result` (`src/superbrain/application/_skills_usage.py`) and sibling `render_episode_outcome` (`src/superbrain/application/skills.py`) to fail closed with `ErrorCode.NOT_FOUND` whenever `not row_checkout_id` (`None` or empty) — including under repo-level `Scope(repo_id, None)` or `selected_scope=None` — and to verify `policy.allows(principal, Scope(row_repo_id, row_checkout_id), ...)` against the recovered originating checkout rather than falling back to `selected_scope`.
   - Checked `read_skill_submission_outcome` (`src/superbrain/storage/_skill_queries.py`), `_render_episode` (`src/superbrain/application/_handoff_render.py` + `src/superbrain/storage/_handoff_delivery.py::read_episode_outcome`), and `_verify_retained_row` (`src/superbrain/application/dispatch.py`): `_render_episode` already requires a non-null `ep.checkout_id` from `episodes` and passes `Scope(ep.repo_id, ep.checkout_id)` to `policy.allows`; `_verify_retained_row` masks conflicts via `render_current`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `_checkout_id` and `skill_usage` rows commit atomically in `tx_record_skill_outcome_usage` / `tx_record_submission_outcome`. |
| 2. Restore, rollback and migration rewind state | holds | Restored legacy snapshots lacking `_checkout_id` resolve via `skill_usage` -> `deliveries`/`tasks`, or fail closed (`NOT_FOUND`). |
| 3. Old binaries, old data, version fences | fixed here | Pre-fix rows without `_checkout_id` replay from their true originating checkout if uniquely recoverable, and reject `NOT_FOUND` when unrecoverable even under `Scope(repo_id, None)`. |
| 4. Every path to the same invariant | fixed here | `render_outcome_result` and `render_episode_outcome` share `authorize_stored_outcome_scope`; covers `Scope(repo_id, checkout_id)`, `Scope(repo_id, None)`, `selected_scope=None`, and conflict masking in `dispatch.py`. |
| 5. Concurrency, shutdown and cutoffs | holds | Read-only provenance lookup inside replay verification. |
| 6. Authority, identity and scope | fixed here | Sibling checkout, unregistered/revoked originating checkout under `Scope(repo_id, None)`, and unrecoverable legacy rows all return `NOT_FOUND`. |
| 7. Fail closed at limits and on the unknown | fixed here | `row_checkout_id is None` (empty `applied_refs` or ambiguous/missing provenance) fails `NOT_FOUND` before calling `policy.allows`. |
| 8. What actually left, and to whom | fixed here | No cross-checkout leakage or `IDEMPOTENCY_CONFLICT` oracle on repo-level replay of unrecoverable legacy rows. |
| 9. The world outside the daemon | not applicable | Daemon RPC replay boundary. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_usage.py::test_codex_remediation_i7_i12` observed RED (`idempotency_conflict != not_found` at line 1208) before fix and GREEN after fix across: empty-`applied_refs` legacy row under `scope_1`/`Scope(repo_id, None)`/`render_stored(..., None)`, `skill_episode_result` without checkout under `Scope(repo_id, None)`/`None`, and resolvable legacy row under `Scope(repo_id, None)` before/after `workspace_checkout` deletion. |
| 11. The document agrees with itself | holds | Matches §7.4 idempotency scope masking contract. |

---

### Important #6 (I8) — Historical Handoff `ReadAck` Replay with `artifact_kind="handoff"`

1. **Invariant.** Equivalent wire representations of a historical receipt must validate during idempotent replay only when the resolved send attempt proves matching identity and unmodified payload fields.
2. **Sibling sweep.**
   - Updated `_verify_legacy_read_ack_hmac` (`src/superbrain/application/idempotency.py`): generates candidate stripped forms when `artifact_kind == "handoff"` (stripping only `artifact_kind`, and stripping `artifact_kind + artifact_id + revision_epoch` when applicable), while rejecting stripping whenever `"artifact_digest"` is present or `artifact_kind` is non-handoff, and enforcing `resolve_send_attempt` match (`attempt.artifact_kind == "handoff"`, `principal_id`, `task_id`, `artifact_id`, `revision_epoch`, `revision`, `resource_digests`) for every stripped ACK.
   - Checked `submit_episode` and `record_outcome` callers in `dispatch.py` and `verify_request_hmac`: both route through `_verify_legacy_read_ack_hmac`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure verification over committed `idempotency` and `artifact_send_attempt` rows. |
| 2. Restore, rollback and migration rewind state | holds | Restored historical `idempotency` HMACs remain verifiable against restored `artifact_send_attempt` rows. |
| 3. Old binaries, old data, version fences | fixed here | Supports legacy 4-key and 6-key handoff `ReadAck`s upgraded with `artifact_kind="handoff"`. |
| 4. Every path to the same invariant | fixed here | Handles 4-key, 6-key, `submit_episode`, `record_outcome`, and `(read_acks x applied_refs)` combinations uniformly. |
| 5. Concurrency, shutdown and cutoffs | holds | Stateless verification helper. |
| 6. Authority, identity and scope | fixed here | Requires resolved `send_attempt.artifact_kind == "handoff"` when stripping `artifact_kind="handoff"`, blocking cross-binding onto `skill` attempts. |
| 7. Fail closed at limits and on the unknown | fixed here | Tampered digests, `skill` attempts masquerading as `handoff`, and mismatched `task_id`/`revision` return `False`. |
| 8. What actually left, and to whom | holds | Replay returns original stored outcome without re-execution. |
| 9. The world outside the daemon | not applicable | Protocol HMAC verification boundary. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py::test_i8_legacy_handoff_read_ack_hmac_with_artifact_kind` verifies 4-key and 6-key handoff ACKs with `artifact_kind="handoff"` pass AND cross-binding a `skill` attempt with `artifact_kind="handoff"` fails (`False`). |
| 11. The document agrees with itself | holds | Consistent with SP2/SP3 upgrade replay guarantees. |

---

### Important #7 (I9) — Frozen `bd4ef4b` Binary Version Fence Oracle Completeness

1. **Invariant.** Backward-compatibility failure fences must unconditionally execute the actual baseline binary across every startup and maintenance entry point and verify refusal prior to persistent mutation.
2. **Sibling sweep.**
   - Updated `test_codex_remediation_c1_c3_i6_i9_m2` (`tests/storage/test_sp3_skill_restore.py`): asserts `arch.returncode == 0 and tar_file.exists()` unconditionally, executes the archived `bd4ef4b` `src/` in an isolated subprocess across all five entry points (`open_runtime`, `migrate`, `restore`, `backup`, and `gc`), and asserts `brain.db`, `policy.db`, `restore_epoch`, and directory/staging state hashes remain byte-identical after **each** operation.
   - Checked `src/superbrain/storage/store.py`, `policy_store.py`, `restore.py`, `backup.py`, `migrate.py`, `cas.py`: all enforce `schema_version <= code_version` before mutating database or staging state.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Rejection occurs before any DB write or staging directory creation. |
| 2. Restore, rollback and migration rewind state | fixed here | Both `restore_policy` and `restore_store` probes fail `UNSUPPORTED_VERSION` with zero DB/staging changes. |
| 3. Old binaries, old data, version fences | fixed here | Real `git archive bd4ef4b src` subprocess test cannot silently skip on archive failure. |
| 4. Every path to the same invariant | fixed here | Tests `open_runtime`, `migrate_database`, `restore_policy`, `restore_store`, `create_policy_backup`, `create_store_backup`, and `cas.collect_garbage`. |
| 5. Concurrency, shutdown and cutoffs | holds | `acquire_writer` releases cleanly on error. |
| 6. Authority, identity and scope | holds | Matching `store_id` ensures backup/store identity passes so version fence itself fires. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing archive or unexpected pass fails the test unconditionally. |
| 8. What actually left, and to whom | holds | Upgraded `(12, 9)` databases remain untouched. |
| 9. The world outside the daemon | fixed here | Subprocess execution against on-disk SQLite files and staging directories. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` asserts per-probe `OK:<label>` and full DB + directory/staging snapshot equality after every probe. |
| 11. The document agrees with itself | holds | Covers every entry point listed in `docs/design/sp3-restore-and-crash-matrix.md` §2. |

---

### Important #8 (I10) — Fence-Safe Markdown Section Extraction on Partial Patches

1. **Invariant.** Partial Markdown patch parsing must preserve every omitted section verbatim by recognizing top-level section boundaries only outside properly matched fenced code blocks.
2. **Sibling sweep.**
   - Rewrote `extract_sections` and `_strip_single_fence_marker` in `src/superbrain/core/_kernel_skills.py` (and updated `src/superbrain/application/skills.py` import, removing the old copy from `_skills_activate.py`): tracks fence character and opening length (` ``` ` vs ` ```` `, `~~~`), rejects closing fences shorter than opening length or with non-whitespace info strings, requires blank-line predecessor (or start of body) on top-level headers, and resolves the outermost ordered section chain from the end so repeated heading names inside earlier sections (e.g. `## Procedure` inside `when_to_use`) do not split bodies prematurely.
   - Checked `render_skill_md` (`src/superbrain/core/_kernel_skills.py`) and `patch_skill_op` (`src/superbrain/application/_skills_activate.py`): `render_skill_md` emits the exact canonical order and `patch_skill_op` uses `extract_sections` for all omitted fields.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Pure in-memory text parser prior to transaction. |
| 2. Restore, rollback and migration rewind state | not applicable | Pure parser helper. |
| 3. Old binaries, old data, version fences | holds | Compatible with all canonical `render_skill_md` payloads. |
| 4. Every path to the same invariant | fixed here | Single canonical `extract_sections` in `core/_kernel_skills.py` used by all `skill_patch` calls. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear single-pass line scan, zero backtracking. |
| 6. Authority, identity and scope | holds | Preserves risky commands inside inherited sections so risk classification remains intact on metadata-only patches. |
| 7. Fail closed at limits and on the unknown | fixed here | Nested 3-backtick fences inside 4-backtick outer blocks and unclosed fences never misclose or drop `## Verification`. |
| 8. What actually left, and to whom | holds | Omitted bodies remain verbatim across patches. |
| 9. The world outside the daemon | not applicable | Pure Python helper. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies `## Procedure` inside `when_to_use`, 4-backtick over 3-backtick fences, nested `### Substep`, and `## Verification` / `## Harness Notes` survival across title-only patches. |
| 11. The document agrees with itself | holds | Matches canonical section order from SP3-1/O11. |

---

### Important #9 (I11) — `context_budget_tokens` Enforcement on Replay Renders

1. **Invariant.** Both fresh task context assembly and any subsequent replay render must enforce the original token budget against the items actually rendered under current policy.
2. **Sibling sweep.**
   - Added `context_budget_tokens: int | None` to `CreateWorkTaskResult` / `WorkDeliveryRecord` (`src/superbrain/ports/handoff.py`), persisted `context_budget_tokens` in `deliveries` (`src/superbrain/storage/_handoff_delivery.py` with `ALTER TABLE` / column migration guard in `handoffs.py`), passed `budget_tokens` from `_prepare_work_task` (`src/superbrain/application/_handoff_prepare.py`), and re-evaluated `utf8_byte_v1_tokens(cont_bytes)` and `utf8_byte_v1_tokens(cont_bytes + skill_bytes)` in `_render_delivery` (`src/superbrain/application/_handoff_render.py`) so replay drops `continuity_items` whole if un-redacted policy makes rendered items exceed `context_budget_tokens`.
   - Checked `src/superbrain/application/_skills_delivery.py` (`read_delivered_l0_items_op`): reads skill L0 items constrained by delivery budget.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `context_budget_tokens` persists inside `deliveries` row in the same `KernelTx`. |
| 2. Restore, rollback and migration rewind state | fixed here | Policy restore lifting handoff redaction cannot cause replay to exceed the original `context_budget_tokens`. |
| 3. Old binaries, old data, version fences | fixed here | `_handoff_delivery.py` / `handoffs.py` handles nullable `context_budget_tokens` cleanly on existing deliveries tables. |
| 4. Every path to the same invariant | fixed here | Fresh `prepare_task` and idempotent replay `_render_delivery` both enforce `context_budget_tokens`. |
| 5. Concurrency, shutdown and cutoffs | holds | Budget checked deterministically against rendered `canonical_json` item sizes. |
| 6. Authority, identity and scope | holds | Preserves redaction and scope authorization identically. |
| 7. Fail closed at limits and on the unknown | fixed here | Over-budget continuity drops whole (`[]`) rather than spilling over budget on replay. |
| 8. What actually left, and to whom | fixed here | Delivered payload never exceeds `context_budget_tokens` after policy un-redaction. |
| 9. The world outside the daemon | not applicable | MCP `prepare_task` response assembly. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_delivery.py` (`test_codex_remediation_c3_i5_i11`) exercises redacted-at-prepare -> un-redacted-at-replay budget enforcement. |
| 11. The document agrees with itself | holds | Matches SP3-4 token budget ceiling specification. |

---

### Important #10 (I12) — Accurate Provenance Distinction (`nominated` vs `served_only` vs `read_ack`)

1. **Invariant.** Telemetry provenance must credit a higher delivery or read level only when durable send-attempt and acknowledgment evidence proves that exact stage occurred.
2. **Sibling sweep.**
   - Updated `read_applied_skill_read_source_in_db` (`src/superbrain/storage/_skill_queries.py`): credits `"delivery"` on `declared_applied` ONLY when `skill_delivery_items` matches AND an `artifact_read_ack` + `artifact_send_attempt(read_mode='delivery')` (or recorded `read_ack` `skill_usage_events` row) exists; removed the fallback that credited `artifact_send_attempt(state='served_only', read_mode='explicit')` as `"explicit"` without a `ReadAck`.
   - Checked `tx_record_work_delivery_skills` / `tx_record_skill_outcome_usage` (`src/superbrain/storage/_skill_usage_store.py`) and `src/superbrain/storage/_skill_delivery_store.py`: `prepare_task` records `"nominated"` (never `"delivery"`/`"served_only"`), `get_artifact` flush records `"served_only"`, and `ReadAck` advances to `"read_ack"`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Usage level and event provenance write in one `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Standard `skill_usage` and `skill_usage_events` rows. |
| 3. Old binaries, old data, version fences | holds | Schema unchanged. |
| 4. Every path to the same invariant | fixed here | Separates `nominated`, `served_only`, `read_ack`, and `declared_applied` provenance across delivery and explicit paths. |
| 5. Concurrency, shutdown and cutoffs | holds | Reads committed `artifact_read_ack` and `skill_delivery_items` inside TX. |
| 6. Authority, identity and scope | fixed here | Requires `artifact_read_ack` scoped to `(task_id, principal_id)` before crediting `"delivery"` or `"explicit"`. |
| 7. Fail closed at limits and on the unknown | fixed here | Un-ACKed nominated or `served_only` refs record `read_mode=None` (`applied_read_source="unserved"`). |
| 8. What actually left, and to whom | holds | Analytics accurately reflect verified reads rather than mere nominations or un-ACKed flushes. |
| 9. The world outside the daemon | not applicable | Store telemetry accounting. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_usage.py::test_codex_remediation_i7_i12` checks 5 refs (`ref_deliv` ACKed -> `"delivery"`, `ref_nom_only` -> `None`, `ref_exp` ACKed -> `"explicit"`, `ref_exp_unacked` `served_only` -> `None`, `ref_other` -> `None`). |
| 11. The document agrees with itself | holds | Matches SP3-5 5-level `SkillUsage` funnel definition. |

---

## Minor Findings

### Minor #1 (`docs sync`) — Aligning SP3 Crash Matrix with SP1 `skill_activation_grants`

1. **Invariant.** All design matrices describing the same crash-recovery mechanism must specify identical durable table names, grant lifecycle states, intent prefixes, and termination reasons.
2. **Sibling sweep.**
   - Updated `docs/design/sp3-restore-and-crash-matrix.md` lines 25 and 42–43 to specify `skill_activation_grants`, `reject:` intent prefix, `_reconcile_reject_grant`, `applied_intents`, and exact end reasons (`committed`, `reconciled`, `dr_lock_active`, `invalidated_by_fence`, `closure_unavailable`, `base_head_conflict`), matching `docs/design/sp1-crash-table.md` lines 220–223.
   - Checked `tests/support/sp3_crash_cases.py` and `tests/architecture/test_sp3_skill_contract.py`: crashpoint names (`skill.activate.after_policy_before_head_commit`, `skill.activate.after_head_commit_before_grant_end`, `skill.after_cas_stage_before_commit`, `skill.after_commit_before_ack`, `restoring.store.after_pin_loss_stage`) match across both docs and code.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Both crash rows match the actual atomic grant + `applied_intents` implementation. |
| 2. Restore, rollback and migration rewind state | holds | Post-crash `restore_store` behavior matches in both tables (`invalidated_by_fence`). |
| 3. Old binaries, old data, version fences | holds | `POLICY_V9_MIGRATION` tables match doc description. |
| 4. Every path to the same invariant | holds | Both activation and rejection grant recovery documented consistently. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation alignment. |
| 6. Authority, identity and scope | holds | Documents `manual_submission_enabled`, `signer_id`, and DR lock checks identically. |
| 7. Fail closed at limits and on the unknown | holds | Documents fail-closed closure and fence outcomes. |
| 8. What actually left, and to whom | not applicable | Documentation alignment. |
| 9. The world outside the daemon | not applicable | Documentation alignment. |
| 10. Evidence and oracles | holds | Verified against `docs/design/sp1-crash-table.md` and `src/superbrain/application/_skills_activate.py`. |
| 11. The document agrees with itself | fixed here | Removed stale `recovery_grant` / `apply_turn_intent` references from `docs/design/sp3-restore-and-crash-matrix.md`. |

---

### Minor #2 (M1) — JSON Schema & Runtime Resource Validation Alignment

1. **Invariant.** Published input JSON Schemas must enforce the same structural, path, encoding, and uniqueness constraints that the runtime wire validator rejects.
2. **Sibling sweep.**
   - Updated `schemas/mcp-tools-v2.json` (`SkillResourceInput`, `SkillDraftInput`, `SkillPatchInput`): added `pattern` rejecting traversal/leading-dot/backslash/colon/control chars, `not` rejecting `SKILL.md` (case-insensitive), conditional `allOf` `if/then` enforcing valid Base64 padding/alphabet when `encoding == "base64"`, `uniqueItems: true`, non-whitespace `\S` pattern on `title`/`when_to_use`, and documented casefold-duplicate rejection matching `src/superbrain/core/_wire_skills.py`.
   - Checked `HandoffPatchInput` and `SkillPinInput` in `schemas/mcp-tools-v2.json` and `src/superbrain/core/_wire_handoff.py`: no unaligned resource sub-schemas.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Static wire schema validation. |
| 2. Restore, rollback and migration rewind state | not applicable | Static wire schema validation. |
| 3. Old binaries, old data, version fences | holds | Wire schema 2.0 remains backward-compatible for all valid inputs. |
| 4. Every path to the same invariant | fixed here | Draft and patch schemas both reference aligned `SkillResourceInput`, `title`, and `when_to_use` constraints. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Stateless validation. |
| 6. Authority, identity and scope | holds | Prevents malformed/traversal resource names from passing client-side schema validation. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects `../ok.txt`, `SKILL.md`, bad Base64, and whitespace-only titles in both JSON Schema and runtime normalizer. |
| 8. What actually left, and to whom | holds | Client schema accurately advertises server constraints. |
| 9. The world outside the daemon | not applicable | Schema contract file. |
| 10. Evidence and oracles | fixed here | `tests/contract/test_mcp_v2_schema.py` verifies schema & runtime parity on invalid Base64, traversal path `../ok.txt`, `SKILL.md`, and casefold duplicates (`_wire_skills.py`). |
| 11. The document agrees with itself | fixed here | Schema `description`, `pattern`, `allOf`, and `_wire_skills.py` agree. |

---

## Behavioral Mutation Receipts (Bug-Proof Testing)

1. **Mutant 1 (C1 — `_same_db_path` in `src/superbrain/storage/_policy_skills_schema.py`):**
   - **Mutation:** Replaced `_same_db_path(candidate, expected)` body with `return True` (disabling live `brain.db` path pinning).
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-mut-a" tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1216` (`AssertionError: assert <ErrorCode.INTEGRITY_FAILURE: 'integrity_failure'> is <ErrorCode.IDENTITY_MISMATCH: 'identity_mismatch'>` — failed to reject `bkp_copy` for `IDENTITY_MISMATCH`).
   - **Restored & verified GREEN.**

2. **Mutant 2 (C1 — `in_transaction` guard in `src/superbrain/storage/_policy_skills_schema.py`):**
   - **Mutation:** Disabled `if store.in_transaction:` (`if False and store.in_transaction:`).
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-mut-a2" tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1233` (`Failed: DID NOT RAISE BrainError` on open `BEGIN` `live_conn`).
   - **Restored & verified GREEN.**

3. **Mutant 3 (I4 — `revision_epoch is None` fallback in `src/superbrain/storage/workspaces.py`):**
   - **Mutation:** Removed `if ref.source.revision_epoch is None: return False` and restored the pre-fix `else:` SQL query omitting `revision_epoch` in `StoreSourceRestrictions._skill_resolves`.
   - **Discovery:** Initial run revealed `rt_l1_chk` in `test_sp3_skill_restore.py` was still under DR lock (masking the epochless check). Added unlocked-DR positive twin (`exact_ep_dr` -> `is_restricted is False` and `resolve_skill_source_for_egress is True`) plus negative twins (`epochless_dr`, `wrong_ep_dr`).
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-mut-b3" tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1345` (`AssertionError: assert False is True` on `restrictions_dr.is_restricted(epochless_dr)`).
   - **Restored & verified GREEN:** All 5 targeted test nodes pass (`5 passed in 10.43s`).
