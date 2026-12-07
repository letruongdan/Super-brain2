# SP3-6 Codex Round 1 Remediation — 3-Part Fix Notes (`C1–C3`, `I1–I12`, `M1–M2`)

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent Codex Round 2 review on branch `execute_sprint_3_plan`.

---

## Critical Findings

### C1 — DR Reconcile Coverage Digest, Per-Ref Classification, Persistence & `restore_epoch` Bypass

1. **Invariant.** Disaster-recovery reconciliation of authority blocks must atomically bind every store snapshot item to an explicit, disjoint disposition verified against live store identity and restore epoch before persisting re-applied blocks and unlocking serving.
2. **Sibling sweep.**
   - Updated `compute_skill_reconcile_manifest_digest` (`src/superbrain/storage/_policy_skills.py`): binds 100% sorted `store_refs` alongside disjoint `reapplied_revocations`, `reapplied_quarantines`, `reapplied_quarantined_digests`, and `confirmed_active_refs`.
   - Updated `_read_store_snapshot_details` and `PolicySkillMixin.reconcile_skill_blocks` (`src/superbrain/storage/_policy_skills.py`): accepts `Store`, `Path`, and `sqlite3.Connection`, resolving live `restore_epoch` strictly for all three (via `DataRoot` or `restore_epoch_path` or `PRAGMA database_list` `main` parent dir, failing closed on `:memory:`/missing `restore_epoch`), verifying `store_id` and `base_restore_epoch == live_epoch`, enforcing 100% disjoint ref coverage, and persisting `skill_revocations` + `quarantine` (with `intents` JSON payload) + active-ref re-check inside `apply_reconcile_skill_blocks_in_tx` under ONE `_authority_tx()`.
   - Checked `Store.reconcile_policy` and `SkillRestoreStageHook.on_stage_store`: both read live `restore_epoch` cleanly and propagate DR locks without bypassing policy authority.
   - Checked accounting DR reconcile locks (`_policy_accounting.py`): independent `accounting_locks` path with no skill block disposition gap.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Revocations, quarantine rows/intents, lock unlock, and `policy_revision` commit in one `BEGIN IMMEDIATE` `_authority_tx()`. |
| 2. Restore, rollback and migration rewind state | fixed here | Lost `quarantine` / `skill_revocations` after `policy` DR restore are persistently restored during unlock and carried forward. |
| 3. Old binaries, old data, version fences | holds | Schema v9 policy tables and `read_restore_epoch(..., schema_version=...)` enforce v12/v9 fences. |
| 4. Every path to the same invariant | fixed here | `Store`, `Path`, and `sqlite3.Connection` callers all resolve and strictly validate `store_id` + live `restore_epoch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `trust_generation` and `policy_revision` staleness re-checked inside `_authority_tx()` before commit. |
| 6. Authority, identity and scope | fixed here | Signed `POLICY_CHANGE` approval binds `snapshot_coverage_digest` over all dispositions plus `base_restore_epoch`. |
| 7. Fail closed at limits and on the unknown | fixed here | `:memory:` DB, un-resolvable dir, missing snapshot ref, overlapping dispositions, or blocked active confirm fail closed. |
| 8. What actually left, and to whom | holds | Skill serving remains blocked under DR lock until valid unlock commits cleanly. |
| 9. The world outside the daemon | not applicable | Offline/maintenance policy authority reconciliation only. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` in `tests/storage/test_sp3_skill_restore.py` exercises `Path` + `:memory:` + partial confirm + resource quarantine persistence. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` DR reconcile matrix. |

---

### C2 — Skill Privacy Bypass on `capabilities`, `resource_names`, and Non-UTF-8 Resource Payloads

1. **Invariant.** Every user-supplied field, name, tag, capability, and attachment payload of a submitted skill must pass deterministic privacy inspection without silent decode skips before any storage write occurs.
2. **Sibling sweep.**
   - Added `apply_skill_privacy_op` (`src/superbrain/application/_skills_activate.py`) and wired all `skill_draft` / `skill_patch` paths in `SkillService` (`src/superbrain/application/skills.py`): inspects `capabilities` and `resource_names` together with all Markdown text fields and `tags`, and decodes every attachment payload with strict UTF-8 (`errors="strict"`), raising `ErrorCode.INVALID_INPUT` on `UnicodeDecodeError` with zero CAS or SQLite writes.
   - Checked `PrivacyFilter` (`src/superbrain/application/privacy.py`): no exceptions caught around UTF-8 decode.
   - Checked `_wire_skills.py` (`_validate_common_skill_fields`, `validate_skill_draft`, `validate_skill_patch`): schema validation enforces `base64`/`utf-8` wire encoding while `apply_skill_privacy_op` gates secret/binary rejection pre-TX.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Rejection occurs before staging CAS blobs or starting `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Clean rejected requests leave zero unreferenced CAS blobs or revision rows. |
| 3. Old binaries, old data, version fences | holds | Only affects live ingestion on SP3 endpoints. |
| 4. Every path to the same invariant | fixed here | Both `skill_draft` and `skill_patch` (text or resource updates) share `apply_skill_privacy_op`. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic pre-commit CPU check before TX open. |
| 6. Authority, identity and scope | holds | Uses repo `filter_policy_for(flags)` from `PolicyStore` flags. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-UTF-8 bytes in `base64` resources fail closed with `ErrorCode.INVALID_INPUT` instead of skipping privacy scan. |
| 8. What actually left, and to whom | fixed here | Secret strings in `capabilities` or `resource_names` cannot enter `brain.db` or CAS. |
| 9. The world outside the daemon | not applicable | Daemon ingestion gate; no disk export. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies `capabilities` secret, `resource_names` secret, binary non-UTF-8 resource rejection + 0 CAS/DB writes; surgical mutation of `apply_skill_privacy_op` confirmed RED -> GREEN. |
| 11. The document agrees with itself | holds | Satisfies privacy P1–P5 across all skill fields and attachments. |

---

### C3 — `l1_ref` Quarantine Gaps Across Selection, Search, Delivery, Read, Pin & Restore

1. **Invariant.** Quarantine enforcement over a content-addressed artifact must treat every closure member (`digest`, `l1_ref`, and attachment digests) identically so no read, search, nomination, pin, or restore path reveals or retains an item whose body digest is quarantined.
2. **Sibling sweep.**
   - Added `l1_ref: str` to `SkillRevisionView` (`src/superbrain/ports/_skill_ports.py`) and `SkillCandidateRow` (`src/superbrain/storage/_skill_delivery_store.py`) and added shared `is_closure_quarantined` helper (`src/superbrain/domain/skills/eligibility.py`).
   - Updated `SkillStore.get_status_by_ref`, `list_heads_in_scope`, `read_revision_content` (`src/superbrain/storage/skills.py`), `_skills_delivery.py` (`_to_candidate`, `_resolve_read_status`, `prepare_skill_get_artifact_op`, `render_skill_get_artifact_op`, `read_delivered_l0_items_op`), `_skills_delivery_tx.py` (`record_work_delivery_skills_tx`), `SkillRestoreStageHook._is_ref_active_and_readable` (`src/superbrain/storage/_skill_restore.py`), and `SkillService` / `_skills_activate.py`: all enforce `is_closure_quarantined(closure_digest=..., l1_ref=..., resource_digests=..., is_quarantined=...)`.
   - Updated `_read_store_snapshot_details` (`src/superbrain/storage/_policy_skills.py`): includes `l1_ref` in `all_known_digs` and `confirmed_active_refs` quarantine check during DR reconcile.
   - Checked `_skill_usage_store.py` (`record_outcome` `applied_refs`): checks `is_closure_quarantined` via `SkillStore.get_status_by_ref` -> `SkillStatus.QUARANTINED`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Quarantine status is queried directly from `policy.db` before any CAS read. |
| 2. Restore, rollback and migration rewind state | fixed here | `SkillRestoreStageHook` strips pins when only `l1_ref` is quarantined and emits `skill_pin_losses`. |
| 3. Old binaries, old data, version fences | holds | Existing `l1_ref` column already populated on all v12 `skill_revisions`. |
| 4. Every path to the same invariant | fixed here | Selection, search, `prepare_task`, `get_artifact` L0/L1/L2 (fresh + replay), pinning, activation, DR reconcile, and restore share closure check. |
| 5. Concurrency, shutdown and cutoffs | holds | Re-checked at commit time in `record_work_delivery_skills_tx`. |
| 6. Authority, identity and scope | holds | Quarantined `l1_ref` skills are excluded across all callers. |
| 7. Fail closed at limits and on the unknown | fixed here | Quarantine returns `QUARANTINED` / `redacted(quarantined)` with 0 CAS blob reads. |
| 8. What actually left, and to whom | fixed here | Zero metadata or content leakage from `l1_ref`-quarantined revisions. |
| 9. The world outside the daemon | not applicable | Storage/policy quarantine boundary only. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` (pin loss on `ow_d`) and `test_codex_remediation_c3_i5_i11` (delivery/search/get L0+L1+L2+replay with 0 CAS reads). |
| 11. The document agrees with itself | holds | Matches SP3 closure quarantine semantics across SP1–SP3 docs. |

---

## Important Findings

### I1 — Unwired `skill_activate.*` Production Path Through `OperatorService`

1. **Invariant.** High-risk pending skill proposals must complete the full list, inspect, challenge, cryptographic approve/reject, and daemon startup/post-restore recovery lifecycle exclusively through the production operator surface with no auto-export to harness directories.
2. **Sibling sweep.**
   - Added `SkillService.reject_skill`, `find_proposal_revision`, `list_pending_proposals` (`src/superbrain/application/skills.py`) plus `reject_skill_op` (`src/superbrain/application/_skills_activate.py`) and `reject_pending_in_tx` (`src/superbrain/storage/_skill_ops.py`).
   - Added `SkillQueryMixin.list_pending_revisions` / `read_revision_by_epoch_num` (`src/superbrain/storage/_skill_queries.py`).
   - Wired `skill_activation` (`SkillActivationOperatorPort`) across `OperatorService` (`src/superbrain/application/approvals.py`, `_approvals_actions.py`, `_approvals_types.py`), `build_operator_service` (`src/superbrain/composition/operator_entry.py`), `daemon_entry.py`, `_daemon_handoff_factory.py`, and `_daemon_restore.py` (`rebind_authorities` updates `OperatorHandle` after restore).
   - Checked `src/superbrain/cli_api/operator.py`: already dispatches `/v2/operator/proposal/{list,show,approve,reject}` generically by `proposal_id` prefix/response shape without extra hardcoding.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `/approve` uses atomic grant+approval TX (`consume_approval_and_open_skill_activation_grant`) + crash recovery. |
| 2. Restore, rollback and migration rewind state | fixed here | `_daemon_restore.py` rebinds `skill_activation` onto reopened `Runtime` so post-restore operator calls use live handles. |
| 3. Old binaries, old data, version fences | holds | `skill_activate.<id>.<epoch>.<rev>` binds `revision_epoch`. |
| 4. Every path to the same invariant | fixed here | `list`, `show`, `approve`, `reject` work end-to-end; `/apply`, `/continue`, `/rollback` reject `REVISION_CONFLICT`. |
| 5. Concurrency, shutdown and cutoffs | holds | Phase-2 crypto verification stays off `OwnerLoop`; Phase-3 commits on owner thread. |
| 6. Authority, identity and scope | fixed here | Owner isolation (`NOT_FOUND`), `SIGNER_CHANNELS` enforcement, and `TERMINAL` channel block enforced identically to code proposals. |
| 7. Fail closed at limits and on the unknown | fixed here | Invalid `proposal_ref` or non-pending revision fails closed. |
| 8. What actually left, and to whom | holds | Activation/rejection never touches external `.claude/skills` directories. |
| 9. The world outside the daemon | fixed here | Verified `.claude/skills` remains absent after activation. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` runs real Ed25519 SSH-signed `OperatorService` `list`/`show`/`approve`/`reject` + wrong-owner + terminal + apply route rejection. |
| 11. The document agrees with itself | holds | Matches spec §11.3 operator proposal protocol. |

---

### I2 — Non-Atomic Grant Open & DR Lock Reconciliation Leaving Stranded Active Grants

1. **Invariant.** Approval consumption and grant opening must commit in one authority transaction, and recovery reconciliation must terminate every orphaned grant deterministically even while DR serving locks remain active.
2. **Sibling sweep.**
   - Added `PolicySkillMixin.consume_approval_and_open_skill_activation_grant` (`src/superbrain/storage/_policy_skills.py`) and updated `activate_skill_op` (`src/superbrain/application/_skills_activate.py`) to open the grant inside the exact `_authority_tx()` that consumes the HIGH approval.
   - Updated `docs/design/sp1-crash-table.md` line 222 to reflect single atomic policy TX for approval consume + grant open.
   - Updated `reconcile_pending_activations_op` (`src/superbrain/application/_skills_activate.py`): under `dr_blocked`, still closes already-applied same-epoch grants (`"reconciled"`) and closes stranded un-applied grants (`"dr_lock_active"`); on live recovery also validates `manual_submission_enabled` on project repos and CAS closure integrity (`"closure_unavailable"`).
   - Checked `open_skill_activation_grant` standalone callers (test fixtures only): preserved helper cleanly.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Closed window between `consume_approval` and `open_skill_activation_grant`. |
| 2. Restore, rollback and migration rewind state | fixed here | Stranded grants during DR lock are retired (`dr_lock_active`) instead of lingering forever. |
| 3. Old binaries, old data, version fences | holds | Uses standard policy v9 `skill_activation_grants` rows. |
| 4. Every path to the same invariant | holds | Startup and post-restore recovery both call `reconcile_pending_activations`. |
| 5. Concurrency, shutdown and cutoffs | holds | Re-checks live epoch/trust generation before finishing any recovery write. |
| 6. Authority, identity and scope | fixed here | Verifies `manual_submission_enabled` on project scope during recovery. |
| 7. Fail closed at limits and on the unknown | fixed here | DR lock never prematurely activates un-applied grants (`dr_lock_active`). |
| 8. What actually left, and to whom | holds | Only already-applied same-epoch revisions finish reconciliation during DR lock. |
| 9. The world outside the daemon | not applicable | Internal SQLite authority/store recovery. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies both `end_reason == "reconciled"` (applied before DR lock) and `end_reason == "dr_lock_active"` (unapplied) under DR lock. |
| 11. The document agrees with itself | fixed here | Updated `docs/design/sp1-crash-table.md:222` to match implementation. |

---

### I3 — Missing Transactional CAS Closure Verification Before Head Flip

1. **Invariant.** Promoting a pending skill revision to active head must verify that all referenced closure blobs remain held and readable inside the store transaction before mutating status or head pointers.
2. **Sibling sweep.**
   - Added `verify_closure_blobs_in_tx` (`src/superbrain/storage/_skill_queries.py`) and called it inside `SkillStore.activate_pending_revision` (`src/superbrain/storage/skills.py`) inside `txn` before flipping status/head.
   - Pre-checked closure intactness in `activate_skill_op` (`src/superbrain/application/_skills_activate.py`) prior to consuming approval, and caught `NOT_FOUND` / `INTEGRITY_FAILURE` during `reconcile_pending_activations_op` (`end_reason="closure_unavailable"`).
   - Checked `SkillStore.tx_create_revision`: newly created revisions stage & hold all blobs in the same `KernelTx`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Blob verification and head flip happen inside the same `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Snapshot restore missing CAS blobs fails before promoting pending head. |
| 3. Old binaries, old data, version fences | holds | Standard CAS holder checks (`hold_id`, tombstone, blob present & digest verified). |
| 4. Every path to the same invariant | fixed here | Both online activation and offline grant reconciliation verify closure intactness. |
| 5. Concurrency, shutdown and cutoffs | holds | `BEGIN IMMEDIATE` `KernelTx` serializes blob check against head commit. |
| 6. Authority, identity and scope | holds | Preserves `PENDING_APPROVAL` if CAS fails, preventing unverified serving. |
| 7. Fail closed at limits and on the unknown | fixed here | Unlinked/corrupted blob fails activation with `NOT_FOUND` / `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | holds | Corrupted revision never becomes selectable or readable. |
| 9. The world outside the daemon | not applicable | Store/CAS internal invariant. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` removes CAS blob of pending skill, verifies failure + untouched `PENDING_APPROVAL` status, restores blob, verifies activation succeeds. |
| 11. The document agrees with itself | holds | Matches spec §8.8 activation preconditions. |

---

### I4 — Missing Transitive Parent Egress Lineage Inheritance (Case 97) & `StoreSourceRestrictions` Skill Stub

1. **Invariant.** Derived artifacts must transitively inherit the full source identity and provider-egress restrictions of every ancestor regardless of whether the submitting task read those ancestors explicitly.
2. **Sibling sweep.**
   - Added `list_skill_ancestors_in_db` and `skill_lineage_sources_for_ref` (`src/superbrain/storage/_skill_queries.py`), returning ancestor `LineageRef`s (with `revision_epoch`, `revision`, `digest`, `owner_id`, `repo_id`) + `unknown` flag when any ancestor chain link is missing.
   - Wired `SkillService.skill_lineage_for_submission` (`src/superbrain/application/skills.py`) into `_handoff_prepare.py::_apply_skill` (`record_task_lineage(tx, task_id, parent_lineage, unknown=parent_unknown)`).
   - Replaced the fail-open `_skill_resolves` stub in `StoreSourceRestrictions` (`src/superbrain/storage/workspaces.py`) with real resolution enforcing `skill_revisions` existence, `is_skill_revoked`, `is_quarantined` (`ref.digest`, `l1_ref`, attachment digests), tombstones, CAS blob presence/readability, and DR lock fail-closed.
   - Checked `handoff` / `lesson` / `snapshot` source resolvers in `StoreSourceRestrictions`: all already enforce real store/policy checks.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `record_task_lineage` executes inside `_apply_skill`'s single `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Provenance sources persist inside SQLite ledger/projections cleanly. |
| 3. Old binaries, old data, version fences | holds | `LineageRef` retains `revision_epoch` in v12 projections. |
| 4. Every path to the same invariant | fixed here | `skill_patch`, `variant_of`, and explicit MCP reads all feed `p_task_lineage_sources`; `StoreSourceRestrictions` resolves `"skill"` natively. |
| 5. Concurrency, shutdown and cutoffs | holds | Ancestor walk uses immutable `base_ref` DAG in store. |
| 6. Authority, identity and scope | holds | Owner/repo mismatch or `provider_egress_enabled=False` anywhere in ancestry blocks egress. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing ancestor or DR lock marks `unknown=True` / restricted -> egress denied. |
| 8. What actually left, and to whom | fixed here | Outbound egress eligibility refuses derived work when non-egress ancestor exists without prior MCP read. |
| 9. The world outside the daemon | holds | Protects outbound provider egress decisions in review/capture pipelines. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies transitive `ws_neg` -> `OWNER` -> `ws_a` inheritance denies `evaluate_egress_eligibility` (and clean `ws_a` positive twin returns `True`). |
| 11. The document agrees with itself | holds | Matches spec §9/§14.2 & §20 Case 97. |

---

### I5 — Selection vs Delivery & Commit Eligibility Divergence

1. **Invariant.** Skill nomination, delivery recording inside `prepare_task`, and `get_artifact(delivery)` serving must apply identical variant-scoped owner suppression, pin matching, capability compatibility, and unpinned head-currency rules over each step's authoritative snapshot.
2. **Sibling sweep.**
   - Extracted `_has_active_project_fork` and `_delivery_eligibility_reason` in `src/superbrain/application/_skills_delivery.py`: owner suppression checks `(family_id, variant_key)` *and* harness capability compatibility (`variant_key == rev.variant_key` + supported capabilities); unpinned delivery reads require `skills.is_revision_head(ref)` (returning `no_longer_eligible` when superseded after delivery while keeping explicit `get_artifact` independent).
   - Re-verified every nominated revision inside `record_work_delivery_skills_tx` (`src/superbrain/application/_skills_delivery_tx.py`) under `KernelTx` before inserting `skill_delivery_items`.
   - Checked `local.py::_prefilter_skills`: matches the exact `(family, variant, capability)` and pin rules.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Delivery items commit atomically with the `deliveries` row inside `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Uses restored pins and heads consistently. |
| 3. Old binaries, old data, version fences | holds | Schema unchanged (`skill_delivery_items`). |
| 4. Every path to the same invariant | fixed here | Unified selection, TX commit filter, and `get_artifact(delivery)` while preserving explicit-read semantics. |
| 5. Concurrency, shutdown and cutoffs | fixed here | In-TX eligibility re-check prevents committing stale/superseded/pin-changed nominations after selection. |
| 6. Authority, identity and scope | holds | Different-variant project forks do not spuriously hide eligible owner skills. |
| 7. Fail closed at limits and on the unknown | holds | Superseded unpinned delivery reads fail delivery mode with `no_longer_eligible`. |
| 8. What actually left, and to whom | holds | Delivery never serves superseded unpinned revisions. |
| 9. The world outside the daemon | not applicable | Store/application delivery pipeline. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c3_i5_i11` verifies both cross-variant owner delivery and unpinned stale delivery rejection vs explicit `ok`. |
| 11. The document agrees with itself | holds | Matches spec §8.6 delivery & O5 selector rules. |

---

### I6 — Non-No-Op Rewrites Mutating `brain.db` Bytes on Equivalent Restore

1. **Invariant.** When restore pin/loss reconciliation yields the exact multiset of `skill_pins` and `skill_pin_losses` already present in the staged snapshot, the stage hook must exit before opening any write transaction so snapshot bytes stay identical.
2. **Sibling sweep.**
   - Updated `SkillRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_restore.py`): computes full `(target_pins, target_losses)` sets in memory, compares directly against `(staged_pins, staged_losses)` tuples, and returns early before opening `BEGIN IMMEDIATE` / running `DELETE`+`INSERT` whenever identical.
   - Checked `restore_policy` hooks: `SkillPolicyRestoreStageHook` performs no SQLite writes on unchanged state.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Single write transaction runs only when `(target_pins, target_losses)` differs from staged state. |
| 2. Restore, rollback and migration rewind state | fixed here | Eliminates spurious SQLite file-change-counter bumps and B-tree rewrites on equivalent restores. |
| 3. Old binaries, old data, version fences | holds | Still normalizes migrated pre-v12/steady snapshots cleanly when rows actually differ. |
| 4. Every path to the same invariant | holds | Single pin/loss stage hook path handles both empty and non-empty steady-state tables. |
| 5. Concurrency, shutdown and cutoffs | holds | Runs under exclusive maintenance lease during backup staging. |
| 6. Authority, identity and scope | holds | Preserves all authoritative `skill_pin_losses` and cleaned pins identically. |
| 7. Fail closed at limits and on the unknown | holds | Corrupt live `brain.db` still fails `_read_live_rows` -> re-evaluates against staged state safely. |
| 8. What actually left, and to whom | holds | Restored snapshot bytes remain unmodified on idempotent no-op restores. |
| 9. The world outside the daemon | not applicable | Offline snapshot restore staging. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` asserts exact SHA-256 byte equality of `brain.db` across consecutive restores containing pins and pin losses. |
| 11. The document agrees with itself | holds | Matches SP1 restore snapshot invariants. |

---

### I7 — Missing `checkout_id` Authorization on Skill Episode & Outcome Replay/Conflict Masking

1. **Invariant.** Replaying or conflict-probing a committed episode or outcome result must authenticate the caller against the immutable originating `checkout_id` rather than adopting the request's `selected_scope`, masking inaccessible results as `NOT_FOUND`.
2. **Sibling sweep.**
   - Updated `record_skill_submission_outcome` / `read_skill_submission_outcome` (`src/superbrain/storage/_skill_usage_store.py`, `_skill_queries.py`): persists `_checkout_id` inside payload JSON (stripped on read) and joins `episodes` as fallback when rendering legacy rows lacking `_checkout_id`.
   - Updated `render_episode_outcome` (`src/superbrain/application/skills.py`), `render_outcome_result` (`src/superbrain/application/_skills_usage.py`), and `dispatch.py::_verify_retained_row`: enforces originating `checkout_id` match against `selected_scope` across both `render_stored` replay and HMAC conflict branches for `episode_result`, `skill_episode_result`, and `outcome_result`.
   - Checked `handoff` `_handoff_delivery.py` (`read_episode_outcome`, `read_delivery_record`): already strictly verifies `checkout_id` equality.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `_checkout_id` commits inside `skill_submission_outcomes` in the same `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Works cleanly alongside `episodes` fallback join on restored snapshots. |
| 3. Old binaries, old data, version fences | fixed here | Older rows without `_checkout_id` resolve `checkout_id` via `LEFT JOIN episodes`. |
| 4. Every path to the same invariant | fixed here | Covered `skill_episode_result` and `outcome_result` on both replay and idempotency-conflict masking (`dispatch.py`). |
| 5. Concurrency, shutdown and cutoffs | holds | Immutable originating checkout binding once committed. |
| 6. Authority, identity and scope | fixed here | Same-owner, same-repo caller on sibling checkout receives `NOT_FOUND`. |
| 7. Fail closed at limits and on the unknown | fixed here | Prevents distinguishing missing vs unauthorized results via `IDEMPOTENCY_CONFLICT`. |
| 8. What actually left, and to whom | fixed here | Zero cross-checkout episode/outcome metadata leak. |
| 9. The world outside the daemon | not applicable | Daemon RPC replay authorization boundary. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` (`submit_episode` different checkout -> `NOT_FOUND`) and `test_codex_remediation_i7_i12` (`record_outcome` different checkout -> `NOT_FOUND`; same-checkout tamper -> `IDEMPOTENCY_CONFLICT`). |
| 11. The document agrees with itself | holds | Matches §7.4 idempotency/scope masking contract. |

---

### I8 — Historical `record_outcome` Upgrade Replay Failure Across `(read_acks x applied_refs)` Combinations

1. **Invariant.** Post-upgrade idempotent replay must accept every historically valid request digest encoding whose resolved artifact attempts still match, while still rejecting any real field mutation.
2. **Sibling sweep.**
   - Updated `_verify_legacy_read_ack_hmac` (`src/superbrain/application/idempotency.py`): evaluates the 2x2 stripped matrix across `(legacy vs current read_acks)` and `(legacy vs current applied_refs)` while still requiring live `resolve_send_attempt` verification for every stripped `read_ack` (`revision_epoch=0`, `artifact_kind="skill"`, matching principal/task/artifact/digest).
   - Checked `submit_episode` replay paths in `idempotency.py`: `submit_episode` carries `read_acks` without `applied_refs`, handled uniformly by the same helper.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure verification check over committed `idempotency` rows. |
| 2. Restore, rollback and migration rewind state | holds | Upgraded restored snapshots preserve old HMAC rows and replay cleanly. |
| 3. Old binaries, old data, version fences | fixed here | Supports absent/empty `read_acks`, mixed modern-`read_acks` + legacy-`applied_refs`, and legacy-both rows. |
| 4. Every path to the same invariant | fixed here | Covers both `submit_episode` and `record_outcome` symmetrically. |
| 5. Concurrency, shutdown and cutoffs | holds | Stateless helper. |
| 6. Authority, identity and scope | holds | Still enforces bound `send_attempt` principal, task, revision, and digest. |
| 7. Fail closed at limits and on the unknown | fixed here | Any tampered `outcome`, `applied_refs` digest/epoch, or mismatched `read_ack` fails verification -> `IDEMPOTENCY_CONFLICT`. |
| 8. What actually left, and to whom | holds | Valid upgrade replays return exact original committed result with zero re-execution. |
| 9. The world outside the daemon | not applicable | Protocol backward-compatibility boundary. |
| 10. Evidence and oracles | fixed here | Extended `test_sp2_1_r1_historical_i2_read_ack_hmac_replay_and_tamper_rejection` (`tests/application/test_kernel_send_attempts.py`) and `tests/integration/test_sp2_i2_wheel_compat.py` across all combinations + tamper twins. |
| 11. The document agrees with itself | holds | Matches upgrade replay guarantees in SP2/SP3 wheel-compat tests. |

---

### I9 — `bd4ef4b` Version Fence Oracle Using Mocked Migration List Instead of Real Frozen Baseline Binary

1. **Invariant.** Backward-compatibility failure fences must be proved by executing the actual frozen baseline code against upgraded live databases and confirming `UNSUPPORTED_VERSION` refusal before any persistent mutation.
2. **Sibling sweep.**
   - Kept the existing unit fence test in `tests/storage/test_sp3_skill_restore.py` and added a real `git archive bd4ef4b src` subprocess oracle inside `test_codex_remediation_c1_c3_i6_i9_m2`.
   - The subprocess executes the real `bd4ef4b` `open_runtime`, `migrate_database` (`store` and `policy`), `restore_policy` (with an authentic matching-`store_id` v8 backup from the pre-upgrade store), and `restore_store` (with an authentic matching-`store_id` v11 backup) against upgraded `(12, 9)` stores, verifying `UNSUPPORTED_VERSION` on every entry point AND SHA-256 byte equality of both `brain.db` and `policy.db` afterward.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Rejection occurs before staging or DB modification. |
| 2. Restore, rollback and migration rewind state | fixed here | Both `restore_policy` and `restore_store` with real v8/v11 backups refuse `(12, 9)` live pairs cleanly. |
| 3. Old binaries, old data, version fences | fixed here | Tested literally with archived `bd4ef4b` source in isolated `PYTHONPATH` subprocess. |
| 4. Every path to the same invariant | fixed here | Covers startup (`open_runtime`), migrate, `restore_policy`, and `restore_store`. |
| 5. Concurrency, shutdown and cutoffs | holds | Maintenance lease acquisition does not mutate DB files. |
| 6. Authority, identity and scope | holds | Store IDs match cleanly so backup verification passes and live version fence fires. |
| 7. Fail closed at limits and on the unknown | holds | Every tested entry point fails closed with `ErrorCode.UNSUPPORTED_VERSION`. |
| 8. What actually left, and to whom | holds | Upgraded databases remain byte-identical. |
| 9. The world outside the daemon | fixed here | Real subprocess binary/module execution against on-disk SQLite files. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` asserts `BD4EF4B_FENCE_OK` + exact SHA-256 digests of live DBs. |
| 11. The document agrees with itself | holds | Matches schema v12/v9 upgrade compatibility gates. |

---

### I10 — Fragile Regex `extract_sections` Truncating Procedure on Repeated Headers or Fences

1. **Invariant.** Parsing structured skill Markdown during partial patches must preserve every omitted section's exact body, including nested headings and fenced code blocks.
2. **Sibling sweep.**
   - Rewrote `extract_sections` (`src/superbrain/application/_skills_activate.py`) with a deterministic single-pass line scanner tracking fenced code blocks (` ``` ` / `~~~`) and matching only the expected ordered top-level section headers outside fences, slicing exact line spans without stripping nested/repeated headers.
   - Checked `render_skill_md` (`src/superbrain/core/_kernel_skills.py`): emits the exact ordered headers matched by `extract_sections`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Pure in-memory text transformation before TX. |
| 2. Restore, rollback and migration rewind state | not applicable | Pure parser helper. |
| 3. Old binaries, old data, version fences | holds | Works cleanly on any canonical `render_skill_md` revision body. |
| 4. Every path to the same invariant | fixed here | All partial `skill_patch` operations use `extract_sections`. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic scan, O(N) lines, zero ReDoS risk. |
| 6. Authority, identity and scope | holds | Preserves high-risk command strings inside inherited procedure/verification blocks so risk classifier still sees them! |
| 7. Fail closed at limits and on the unknown | holds | Unmatched fenced markers never corrupt top-level headers outside fences. |
| 8. What actually left, and to whom | holds | Omitted sections remain intact in new `SKILL.md` closure. |
| 9. The world outside the daemon | not applicable | Pure Python helper. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10` verifies nested `### Substep`, fenced `## Fake Header`, second `## Procedure`, `## Verification`, and `## Harness Notes` survive a title-only patch. |
| 11. The document agrees with itself | holds | Matches canonical section structure from SP3-1/O11. |

---

### I11 — `prepare_task` Delivery Exceeding `context_budget_tokens` via Over-Budget Continuity L0

1. **Invariant.** Every delivered item in a task context (both continuity L0 and skills) must fit atomically within `context_budget_tokens`, dropping whole continuity rather than exceeding the budget or serving partial truncated text.
2. **Sibling sweep.**
   - Updated `_handoff_prepare.py::_prepare_work_task`, `ports/handoff.py`, `storage/handoffs.py`, and `storage/_handoff_delivery.py`: compares measured continuity L0 token cost (via UTF-8 byte-budget tokenizer) against `context_budget_tokens`; when `continuity_tokens > budget`, sets `omit_continuity=True`, `continuity_tokens=0`, and persists `handoff_served_epoch/rev/digest = None` on `deliveries` so fresh return and replay both drop continuity whole.
   - Checked `render_delivery_handoff_l0` (`_handoff_render.py`): only called when `handoff_served_rev` is non-None, so replay mirrors exact omission.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Continuity binding (`None` vs served rev) persists inside `deliveries` atomically with `skill_delivery_items`. |
| 2. Restore, rollback and migration rewind state | holds | Delivered omission decision travels intact in restored `deliveries` rows. |
| 3. Old binaries, old data, version fences | holds | Nullable `handoff_served_*` columns already exist in delivery schema. |
| 4. Every path to the same invariant | fixed here | Fresh `prepare_task`, replay, redacted handoffs, and multi-byte UTF-8 continuity share the same omission gate. |
| 5. Concurrency, shutdown and cutoffs | holds | Remaining skill budget uses `max(0, total - continuity_tokens)`. |
| 6. Authority, identity and scope | holds | Preserves repo/scope checks unchanged. |
| 7. Fail closed at limits and on the unknown | fixed here | Over-budget continuity drops whole cleanly rather than spilling over budget. |
| 8. What actually left, and to whom | fixed here | `continuity` array is `[]` on tight budget and complete on sufficient budget across replay. |
| 9. The world outside the daemon | not applicable | MCP `prepare_task` response assembly. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c3_i5_i11` verifies real MCP `prepare_task` drops multi-byte UTF-8 continuity at budget=10 and keeps it at budget=4000 across replay. |
| 11. The document agrees with itself | holds | Matches token budget ceiling behavior in SP3-4. |

---

### I12 — `record_outcome` Fabricating `read_mode="delivery"` for Unserved/Explicitly-Read Applied Skills

1. **Invariant.** Recorded outcome provenance for an applied skill may label `read_mode="delivery"` only when an authoritative delivery item proves that ref was served inside that delivery, `"explicit"` only on verified explicit read evidence, and `None` otherwise.
2. **Sibling sweep.**
   - Added `read_applied_skill_read_source_in_db` (`src/superbrain/storage/_skill_queries.py`) and wired it in `SkillUsageMixin.tx_record_skill_outcome_usage` (`src/superbrain/storage/_skill_usage_store.py`): checks `skill_delivery_items` first for `(delivery_id, ref)`, then verified explicit `artifact_read_ack` + `artifact_send_attempt` for `(task_id, principal_id, ref)`, else `None` (`applied_read_source = "unserved"`).
   - Added `"task_id": task_id` to `_record_ack_list_in_tx` event detail alongside existing `read_mode` provenance.
   - Checked `UsageService` / `get_skill_usage_breakdown`: aggregates faithfully from stored `read_mode` values.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Provenance query and usage/event writes execute in one `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Standard `skill_usage` and `skill_usage_events` ledger/table rows. |
| 3. Old binaries, old data, version fences | holds | Schema unchanged (`read_mode` already nullable on `skill_usage`). |
| 4. Every path to the same invariant | fixed here | `read_ack` path and `declared_applied` path both record true source mode. |
| 5. Concurrency, shutdown and cutoffs | holds | Reads committed `skill_delivery_items` and `artifact_read_ack` inside TX. |
| 6. Authority, identity and scope | holds | Explicit check scopes `artifact_read_ack` by `(task_id, principal_id, ref)`. |
| 7. Fail closed at limits and on the unknown | fixed here | Local-only / cross-delivery refs record `read_mode=None` instead of guessing `"delivery"`. |
| 8. What actually left, and to whom | holds | Usage analytics no longer over-credit delivery funnel metrics. |
| 9. The world outside the daemon | not applicable | Store telemetry accounting. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_i7_i12` asserts `(delivery, explicit, None)` across delivered, excluded-explicit, and cross-delivery refs; surgical mutation of `_skill_usage_store.py` caught RED -> GREEN. |
| 11. The document agrees with itself | holds | Matches SP3-5 `SkillUsage` telemetry specification. |

---

## Minor Findings

### M1 — JSON Schema vs Runtime `SkillPatchInput` Divergence

1. **Invariant.** The published JSON Schema for every MCP input object must reject empty/no-op shapes identically to the runtime normalizer.
2. **Sibling sweep.**
   - Added `"anyOf": [{"required": [f]} ...]` over the 9 mutable fields of `SkillPatchInput` in `schemas/mcp-tools-v2.json`.
   - Checked `HandoffPatchInput`, `SkillDraftInput`, `SkillPinInput`: all already aligned between `schemas/mcp-tools-v2.json` and `_wire_skills.py` / `_wire_handoff.py`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Static JSON schema contract. |
| 2. Restore, rollback and migration rewind state | not applicable | Schema definition only. |
| 3. Old binaries, old data, version fences | holds | Wire schema 2.0 remains compatible for all valid patches. |
| 4. Every path to the same invariant | fixed here | Schema `Draft202012Validator` and `validate_skill_patch` both reject `{base_ref, adopt}` and `{base_ref, client_risk_hint}`. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Stateless validation. |
| 6. Authority, identity and scope | holds | Client cannot submit no-op patches carrying `adopt`/`client_risk_hint`. |
| 7. Fail closed at limits and on the unknown | holds | Empty patch object fails schema validation upfront. |
| 8. What actually left, and to whom | holds | Published schema matches daemon validator. |
| 9. The world outside the daemon | not applicable | Schema artifact. |
| 10. Evidence and oracles | fixed here | Extended `tests/contract/test_mcp_v2_schema.py` to assert both `Draft202012Validator` and `normalize_call` reject `{base_ref, adopt}` / `{base_ref, client_risk_hint}`. |
| 11. The document agrees with itself | holds | JSON Schema and `_MUTABLE_SKILL_PATCH_FIELDS` match 1-to-1. |

---

### M2 — Stale `owner_id` / `scope` / `repo_key` on `skill_pins` Conflict Update

1. **Invariant.** Upserting a family pin when transitioning across revisions or scopes must update every scope and ownership metadata column atomically on conflict rather than leaving stale origin metadata.
2. **Sibling sweep.**
   - Updated `upsert_pin_in_tx` (`src/superbrain/storage/_skill_ops.py`) `ON CONFLICT (repo_id, family_id) DO UPDATE SET` to also overwrite `owner_id = excluded.owner_id`, `scope = excluded.scope`, and `repo_key = excluded.repo_key`.
   - Checked `SkillRestoreStageHook._is_ref_active_and_readable` and `apply_restore_pins_in_tx`: rely on `skill_pins` columns accurately reflecting pinned revision scope; both now remain consistent after transitions.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Single SQL `INSERT ... ON CONFLICT DO UPDATE`. |
| 2. Restore, rollback and migration rewind state | fixed here | Restoring after `OWNER -> PROJECT -> OWNER` pin transitions preserves exact pin scope/repo_key. |
| 3. Old binaries, old data, version fences | holds | Schema unchanged (`skill_pins`). |
| 4. Every path to the same invariant | holds | Single pin-upsert SQL helper used by all pin entry points. |
| 5. Concurrency, shutdown and cutoffs | holds | Runs inside `BEGIN IMMEDIATE` `KernelTx`. |
| 6. Authority, identity and scope | fixed here | Pin query/projection reflects live pinned revision's `scope` and `repo_key`. |
| 7. Fail closed at limits and on the unknown | holds | Primary key uniqueness `(repo_id, family_id)` preserved. |
| 8. What actually left, and to whom | holds | Delivered pin metadata matches pinned revision's true scope. |
| 9. The world outside the daemon | not applicable | Internal SQLite pin table. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` pins `OWNER -> PROJECT -> OWNER` and asserts `scope` and `repo_key` track each transition accurately. |
| 11. The document agrees with itself | holds | Consistent with O5/SP3-4 pin model. |
