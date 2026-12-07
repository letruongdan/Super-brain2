# SP3-6 Codex Round 3 Remediation — 3-Part Fix Notes & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan`.

---

## 1. Critical #1 (C1) — Canonical DataRoot Pinning & Snapshot Lock Across DR Commit

1. **Invariant.** Disaster-recovery unlock must bind to the canonical live data store file and hold a snapshot-consistent lock across authority transaction verification and commit.
2. **Sibling sweep.**
   - Extracted `src/superbrain/storage/_policy_skills_snapshot.py` (re-exported via `_policy_skills_schema.py`): added `_strict_canonical_db_match` (`os.path.lexists`, `not islink`, `os.path.samefile`, `os.path.realpath`, parent `samefile`, filename equality), `resolve_canonical_live_store_db` (never queries caller-supplied `sqlite3.Connection`, never opens aliases), `extract_live_store_snapshot_from_conn` (`main.sqlite_master`, `main.meta`, `main.skill_revisions` + canonical `expected_root` `restore_epoch`), `read_live_store_snapshot_details`, and `hold_live_store_snapshot_lock` (`BEGIN IMMEDIATE` with `PRAGMA busy_timeout=100` -> `ErrorCode.REVISION_CONFLICT`).
   - Updated `PolicySkillMixin.reconcile_skill_blocks` (`src/superbrain/storage/_policy_skills.py`): pins canonical `brain.db` and `self._root`, and holds `hold_live_store_snapshot_lock(canon_db)` around `with self._authority_tx() as db:`, re-reading `(tx_epoch, tx_refs, tx_digests)` from `snap_conn` before `apply_reconcile_skill_blocks_in_tx` and committing `policy.db` before releasing the lock.
   - Checked `Store.reconcile_policy` (`src/superbrain/storage/store.py`) and `SkillRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_restore.py`): both operate directly on canonical `DataRoot` / staged DB without external path/connection injection.
   - Checked accounting DR locks (`src/superbrain/storage/_policy_accounting.py`): independent lock table with no external store snapshot argument.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Revocations, quarantine state, lock unlock, and `policy_revision` commit inside one `_authority_tx()`. |
| 2. Restore, rollback and migration rewind state | fixed here | Alias/copy `brain.db` files paired with forged `restore_epoch.json` fail `IDENTITY_MISMATCH`; epoch is read only from canonical `self._root`. |
| 3. Old binaries, old data, version fences | holds | Schema version read from `main.meta`; `13`/`10` fences enforced uniformly. |
| 4. Every path to the same invariant | fixed here | Phase 1 and Phase 2 share `extract_live_store_snapshot_from_conn`; `Store`, `Path`, and `Connection` inputs all resolve to `canon_db`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `hold_live_store_snapshot_lock` (`BEGIN IMMEDIATE`) serializes concurrent `brain.db` writers and detects Phase 1 -> Phase 2 snapshot drift (`REVISION_CONFLICT`). |
| 6. Authority, identity and scope | fixed here | Caller TEMP tables cannot shadow `main.meta` / `main.skill_revisions`. |
| 7. Fail closed at limits and on the unknown | fixed here | Busy writer lock, TEMP shadowing, symlink/hardlink aliases, open tx, and snapshot mutation all abort while keeping DR lock active. |
| 8. What actually left, and to whom | holds | Skill serving stays blocked while DR lock remains active. |
| 9. The world outside the daemon | fixed here | Rejects external hardlink/symlink aliases and caller connection tricks outside canonical `DataRoot`. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` covers TEMP-table shadowing, hardlink/symlink alias with forged epoch, busy writer lock, and Phase 1->2 live store mutation. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 atomic DR reconcile contract. |

---

## 2. Critical #2 (Rejection Grant Fence) — Explicit `grant_action` Discriminator (`POLICY_V10`)

1. **Invariant.** Activation and rejection durability grants must carry an immutable action discriminator checked before nonce consumption and during crash recovery dispatch.
2. **Sibling sweep.**
   - Added `POLICY_V10_MIGRATION` `(10, 10)` in `src/superbrain/storage/kernel_schema.py` and `apply_policy_v10(db)` in `src/superbrain/storage/_policy_skills_schema.py` (adds `grant_action TEXT NOT NULL DEFAULT 'skill_activate' CHECK (grant_action IN ('skill_activate', 'reject'))` and backfills `WHERE intent_id LIKE 'reject:%'`).
   - Updated `SkillActivationGrantRecord`, `SkillActivationGrantView`, `_ACT_GRANT_COLS`, `open_skill_activation_grant_in_tx`, `open_skill_activation_grant`, and `consume_approval_and_open_skill_activation_grant` (`_policy_skills_schema.py`, `_policy_skills.py`, `ports/_skill_ports.py`): enforces `grant_action in {"skill_activate", "reject"}` and exact `approval.action` parity (`ApprovalAction.SKILL_ACTIVATE` <-> `"skill_activate"`, `ApprovalAction.REJECT` <-> `"reject"`) before nonce consumption.
   - Updated `src/superbrain/storage/_policy_authority.py` (`ensure_v2_tables`) to require `grant_action` on `skill_activation_grants` when `target_sv >= 10`.
   - Updated `reject_skill_op`, `activate_skill_op`, and `reconcile_pending_activations_op` (`src/superbrain/application/_skills_activate.py`) to pass explicit `grant_action`, dispatch strictly on `grant.grant_action`, and raise `ErrorCode.INTEGRITY_FAILURE` on any unknown `grant_action`.
   - Checked `src/superbrain/storage/_policy_skills_schema.py::apply_policy_v9`: preserved unchanged for pre-v10 migration tests.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Durable `grant_action` distinguishes reject vs activate recovery deterministically across crashes. |
| 2. Restore, rollback and migration rewind state | fixed here | `POLICY_V10_MIGRATION` backfills historical `reject:*` grants to `'reject'` safely. |
| 3. Old binaries, old data, version fences | fixed here | Policy bumps `9 -> 10`; frozen `04e51fc` rejects `(13, 10)` (`UNSUPPORTED_VERSION`) before opening any grant. |
| 4. Every path to the same invariant | fixed here | Both `open_skill_activation_grant` and `consume_approval_and_open_skill_activation_grant` enforce action matching. |
| 5. Concurrency, shutdown and cutoffs | holds | Nonce is consumed only after `grant_action` / `approval.action` validation passes inside `_authority_tx()`. |
| 6. Authority, identity and scope | fixed here | Rejection approvals cannot open activation grants or promote revisions to `ACTIVE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Mismatched `grant_action`/`approval.action` raises `INVALID_INPUT`; unknown `grant.grant_action` in DB raises `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | holds | Rejected proposals stay non-servable (`REJECTED`). |
| 9. The world outside the daemon | not applicable | Signed approval and local policy-DB boundary. |
| 10. Evidence and oracles | fixed here | `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` tests unknown `grant_action` -> `INTEGRITY_FAILURE`, concurrent reject+activate, and replay refusal; `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` verifies `04e51fc` rejection + v9->v10 backfill. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md` and `docs/design/sp1-crash-table.md` updated with `grant_action`. |

---

## 3. Important #1 (I4/I11 + R1 Upgrade & `NULL` Budget) — `STORE_V13` + `NULL` Budget Replay

1. **Invariant.** Schema upgrades from earlier feature builds must converge all projections and required columns to the current contract, while missing or `NULL` historical delivery budgets must never disable continuity token enforcement.
2. **Sibling sweep.**
   - Added `STORE_V13_MIGRATION` `(13, 13)` in `src/superbrain/storage/kernel_schema.py` and `apply_skill_store_v13(db)` in `src/superbrain/storage/_skill_schema.py`: adds `deliveries.context_budget_tokens INTEGER` if missing, runs `_upgrade_lineage_source_projection` on `p_task_lineage_sources` and `p_field_lineage_sources`, adds `skill_revisions.sections_json TEXT`, and adds/backfills `skill_submission_outcomes.checkout_id`.
   - Updated `src/superbrain/storage/restore.py` (`check_store_restore_fences`, `_check_live_store_fence`, `_check_policy_restore_fence`) and `src/superbrain/composition/_daemon_handoff_factory.py` for pair `(store=13, policy=10)`.
   - Updated `src/superbrain/storage/_handoff_delivery.py`: raises `BrainError(ErrorCode.INTEGRITY_FAILURE, "deliveries.context_budget_tokens column missing")` when the column is absent on `schema_version >= 12`.
   - Updated `src/superbrain/application/_handoff_render.py`: `_render_delivery` uses `effective_budget = rec.context_budget_tokens if rec.context_budget_tokens is not None else _m._DEFAULT_BUDGET_TOKENS` unconditionally whenever `continuity_items` is non-empty.
   - Checked `src/superbrain/application/handoff_service.py` (`execute_readonly` discover path): already defaults missing `context_budget_tokens` to `_DEFAULT_BUDGET_TOKENS`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All migrations execute inside staged `migrate_offline` / `migrate_database` atomic SQLite tx. |
| 2. Restore, rollback and migration rewind state | fixed here | Restore fences bidirectionally reject mixed/stale store vs policy pairs across `(13, 10)` and earlier generations. |
| 3. Old binaries, old data, version fences | fixed here | Frozen `04e51fc` rejects `(13, 10)` with `UNSUPPORTED_VERSION`; `STORE_V13` upgrades Round-1 v12 shapes seamlessly. |
| 4. Every path to the same invariant | fixed here | Discover, fresh prepare, and `render_stored` replay all enforce `effective_budget` (`_DEFAULT_BUDGET_TOKENS` when `NULL`). |
| 5. Concurrency, shutdown and cutoffs | holds | Offline migrations execute under `writer.lock`. |
| 6. Authority, identity and scope | holds | Upgraded lineage projections preserve `source_revision_epoch` for egress checks. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `deliveries.context_budget_tokens` on `schema_version >= 12` fails `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | fixed here | Oversized continuity is dropped whole on historical `NULL`-budget replay when `cont+skills > _DEFAULT_BUDGET_TOKENS`. |
| 9. The world outside the daemon | not applicable | Local store migration and MCP response rendering. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` covers `04e51fc` probe, Round-1 `(12, 9)->(13, 10)` upgrade, lineage queries/rebuild, `NULL`-budget drop, and dropped-column `INTEGRITY_FAILURE`. |
| 11. The document agrees with itself | fixed here | Docs updated to `(store=13, policy=10)`. |

---

## 4. Important #2 (I7) — Immutable Outcome Checkout Provenance

1. **Invariant.** Each committed outcome record must permanently preserve its originating checkout identity independent of subsequent mutable usage overwrites on the same delivery.
2. **Sibling sweep.**
   - Added `skill_submission_outcomes.checkout_id TEXT` in `apply_skill_store_v13` with multi-source backfill (`_backfill_skill_submission_outcome_checkouts` reading `payload_json._checkout_id`, `skill_usage_events.detail_json`, `skill_usage`, `deliveries`/`skill_deliveries`/`tasks`).
   - Updated `record_skill_usage_event_in_db` (`src/superbrain/storage/_skill_usage_store.py`): writes `"outcome_id"` and `"task_id"` into append-only `skill_usage_events.detail_json` when present.
   - Updated `tx_record_outcome_result` and `read_outcome_result` (`_skill_usage_store.py`, `_skill_queries.py`): persists `checkout_id` directly on `skill_submission_outcomes`, reads `checkout_id` column first, falls back to `_checkout_id`, and delegates legacy rows to `resolve_legacy_outcome_checkout_in_db` (`_skill_models.py`) querying `skill_usage_events` (`LIKE` prefilter + exact JSON match on `detail.get("outcome_id")`) unioned with `skill_usage`.
   - Aligned `src/superbrain/application/dispatch.py:339` (`_verify_retained_row`) conflict masking strictly to `{"episode_result", "skill_episode_result"}` (removing `"outcome_result"`): preserves the sealed SP2-4 profile-switch contract (`test_kernel_idempotency.py`, `test_kernel_shim.py` -> reusing the same `idempotency_key` with a switched `selected_scope` returns `IDEMPOTENCY_CONFLICT`), while fresh-key cross-checkout `record_outcome`, `domain.render_stored(..., kind="outcome_result")` on another checkout, and same-scope replay after checkout removal all fail `NOT_FOUND`.
   - Checked `tx_record_skill_episode_result` / `read_skill_episode_result` (`_skill_queries.py`): already resolves checkout immutably via `episodes` fallback and originating session binding.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `skill_submission_outcomes.checkout_id`, `skill_usage`, and `skill_usage_events` commit in one `KernelTx`. |
| 2. Restore, rollback and migration rewind state | fixed here | `STORE_V13` backfills existing outcomes on upgrade. |
| 3. Old binaries, old data, version fences | fixed here | Legacy rows lacking both `checkout_id` and `_checkout_id` resolve cleanly via append-only `skill_usage_events` union `skill_usage`. |
| 4. Every path to the same invariant | fixed here | Same-key switched-scope `record_outcome` matches SP2-4 `IDEMPOTENCY_CONFLICT`; same-scope replay, fresh cross-checkout `record_outcome`, and cross-checkout `render_stored` all enforce immutable checkout provenance. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Subsequent `record_outcome` on the same delivery cannot overwrite earlier outcome checkout provenance. |
| 6. Authority, identity and scope | fixed here | Unregistered checkout causes `NOT_FOUND` on both same-scope replay and `render_stored`; `render_stored` or fresh `record_outcome` from a sibling checkout returns `NOT_FOUND`. |
| 7. Fail closed at limits and on the unknown | holds | Ambiguous (>1 distinct checkout) or unrecoverable legacy checkout returns `None` -> `NOT_FOUND`. |
| 8. What actually left, and to whom | holds | Prevents cross-checkout outcome leakage. |
| 9. The world outside the daemon | not applicable | Store provenance and replay check. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_usage.py` (`test_codex_remediation_i7_i12`, `test_i7_two_outcomes_same_delivery_immutable_checkout_provenance`) verifies switched-scope `IDEMPOTENCY_CONFLICT`, sibling `render_stored` `NOT_FOUND`, fresh sibling `NOT_FOUND`, replay after overwrite, and `NOT_FOUND` after checkout deletion. |
| 11. The document agrees with itself | holds | Matches §7.4 outcome replay authorization contract. |

---

## 5. Important #3 (I8) — Mixed Handoff & Skill `read_acks` Batch Replay

1. **Invariant.** Legacy idempotency signature compatibility must convert and validate only the legacy handoff acknowledgement elements while keeping all non-handoff elements strictly bound by the matched HMAC.
2. **Sibling sweep.**
   - Refactored `_verify_legacy_read_ack_hmac` in `src/superbrain/application/idempotency.py`: preserves non-handoff `read_acks` items (`"artifact_digest"` present or `"artifact_kind" != "handoff"`) unchanged in candidate lists; builds uniform and bounded (`<= 5` convertible items) exact per-item handoff transformation combinations tracking `converted_indices`; combines with `applied_variants`; and validates every `idx in converted_indices` against `resolve_send_attempt(receipt_id)` (`artifact_kind == "handoff"`, `principal_id`, `task_id`, `artifact_id`, `revision_epoch`, `revision`, exact `resource_digests`).
   - Checked `submit_episode` and `record_outcome` callers in `src/superbrain/application/dispatch.py` and `idempotency.py`: both pass `principal_id` and `resolve_send_attempt` into `verify_request_hmac`.
   - Checked `prepare_task` and `get_artifact`: neither carries `read_acks`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Replay verification is read-only before commit. |
| 2. Restore, rollback and migration rewind state | holds | Send attempts are persisted durably in `brain.db`. |
| 3. Old binaries, old data, version fences | fixed here | Replays mixed legacy 4-key/6-key handoff ACKs alongside skill ACKs across schema upgrades. |
| 4. Every path to the same invariant | fixed here | Handles `[handoff, skill]`, `[skill, handoff]`, multi-shape handoff batches, and combined `applied_refs` normalization on both `submit_episode` and `record_outcome`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Combinatorial product capped at `convertible_count <= 5` plus uniform modes to prevent exponential blowup. |
| 6. Authority, identity and scope | fixed here | Every converted index verifies `attempt.principal_id == principal_id` and `attempt.artifact_kind == "handoff"`. |
| 7. Fail closed at limits and on the unknown | fixed here | Tampering any converted handoff field OR any preserved skill ACK field returns `False` (`IDEMPOTENCY_CONFLICT`). |
| 8. What actually left, and to whom | holds | Only matching committed outcomes replay. |
| 9. The world outside the daemon | not applicable | Daemon request HMAC verification. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` exercises all ordering/multi-shape combinations plus tamper twins for both handoff and skill ACK fields. |
| 11. The document agrees with itself | holds | Consistent with canonical request HMAC specification. |

---

## 6. Important #4 (I9) — Frozen `bd4ef4b` Version Fence Contract & Probe Oracle

1. **Invariant.** An older binary confronted with a newer store/policy schema pair must refuse before any write to databases, content-addressed storage, backups, or epochs, while documenting its exact lock behavior.
2. **Sibling sweep.**
   - Updated `docs/design/sp3-restore-and-crash-matrix.md` §2 to specify `(store=13, policy=10)`, accurate `bd4ef4b` contract (low-level APIs leave `writer.lock` byte-identical; `open_runtime`/CLI use monotonic non-downgrading `writer.lock` and rename interrupted staging dirs without touching DB/CAS/backups/epochs), and `04e51fc` rejection of `(13, 10)`.
   - Strengthened `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2`: recursive SHA-256 verification of all tree files, per-probe `writer.lock` checks (`_lock_payload` byte-identical under held lease for low-level APIs; monotonic `writer_epoch >=` for `open_runtime`/CLI), mixed pairs `(13, 8)` & `(11, 10)`, real `superbrain.composition.owner_entry` CLI probes (`serve`, `migrate --offline`, `restore --offline --preview`), interrupted staging probe, and `bd4ef4b` `(11, 8) -> (13, 10)` lineage migration + rebuild check.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Rejection aborts before any store/policy write transaction. |
| 2. Restore, rollback and migration rewind state | fixed here | Tested both forward migration from `(11, 8)` and rollback/restore rejection by frozen `bd4ef4b`. |
| 3. Old binaries, old data, version fences | fixed here | Both `bd4ef4b` `(11, 8)` and `04e51fc` `(12, 9)` reject `(13, 10)` and mixed pairs with `UNSUPPORTED_VERSION`. |
| 4. Every path to the same invariant | fixed here | Tested `Store.open`, `PolicyStore.open`, `migrate_database`, `restore_store`, `restore_policy`, `admit_existing_pair`, `open_runtime`, and `owner_entry` CLI subcommands. |
| 5. Concurrency, shutdown and cutoffs | holds | `writer.lock` lease epoch never downgrades across refused openings. |
| 6. Authority, identity and scope | holds | Zero reads past `meta` fence checks before schema rejection. |
| 7. Fail closed at limits and on the unknown | fixed here | Mixed `(13, 8)` and `(11, 10)` both fail closed `UNSUPPORTED_VERSION`. |
| 8. What actually left, and to whom | holds | Zero error-path leakage or DB writes. |
| 9. The world outside the daemon | fixed here | Real subprocesses against clean `git archive bd4ef4b src` and `git archive 04e51fc src`. |
| 10. Evidence and oracles | fixed here | Recursive tree SHA-256 hashes + per-probe lock assertions in `test_sp3_skill_restore.py`. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md` §2 aligns 1:1 with actual `bd4ef4b` behavior. |

---

## 7. Important #5 (I10) — Lossless Partial `skill_patch` via `sections_json`

1. **Invariant.** Partial skill edits must preserve every omitted canonical section verbatim without lossy re-parsing of rendered Markdown when structured section payloads are known.
2. **Sibling sweep.**
   - Added `skill_revisions.sections_json TEXT` in `apply_skill_store_v13` and `SKILL_REVISIONS` DDL (`src/superbrain/storage/_skill_schema.py`), `sections` field + `encode_sections_json` (`src/superbrain/storage/_skill_models.py`), `sections` on `SkillRevisionView` & `tx_create_revision` (`src/superbrain/ports/_skill_ports.py`), and persisted `sections_json` across all revision creation paths (`src/superbrain/storage/_skill_ops.py`, `src/superbrain/storage/skills.py`).
   - Updated `SkillService._prepare_skill_patch` (`src/superbrain/application/skills.py`): uses `parent.sections` directly whenever non-`None`, falling back to `extract_sections` only for legacy `sections_json IS NULL` rows; `_build_revision_effect` stores `sections` on newly created draft/patch revisions.
   - Hardened legacy `extract_sections` (`src/superbrain/core/_kernel_skills.py`): handles CRLF line endings/fences (`\r`) and recovers cleanly when an unclosed code fence swallows subsequent sections.
   - Checked `src/superbrain/storage/_skill_delivery_store.py` (`REV_COLS` consumer via `decode_revision_row`) and `src/superbrain/storage/_skill_ops.py` / `_skill_queries.py`: all `REV_COLS` queries updated uniformly to 32 columns including `sections_json`; also fixed `raw[:-1]`/`raw[-1]` suffix decoding in `list_active_candidates_sql`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `sections_json` commits inside the same `skill_revisions` row transaction as `l1_ref`. |
| 2. Restore, rollback and migration rewind state | fixed here | `STORE_V13` adds nullable `sections_json` so pre-v13 rows fall back gracefully (`None`). |
| 3. Old binaries, old data, version fences | fixed here | Legacy rows (`sections_json = NULL`) retain CRLF- and fence-hardened `extract_sections` fallback. |
| 4. Every path to the same invariant | fixed here | Draft creation, patch creation, and `tx_create_revision` / catalog import all populate `sections_json`. |
| 5. Concurrency, shutdown and cutoffs | holds | Immutable per revision once stored. |
| 6. Authority, identity and scope | holds | Content digest covers rendered Markdown; privacy checks still run on normalized sections. |
| 7. Fail closed at limits and on the unknown | fixed here | Corrupt `sections_json` in `skill_revisions` raises `ValueError`/fail-closed; unclosed fence recovery prevents missing required legacy sections. |
| 8. What actually left, and to whom | holds | Omitted sections are preserved byte-for-byte across chained partial patches. |
| 9. The world outside the daemon | not applicable | Skill Markdown persistence and patching. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` exercises repeated headings, fenced `## Harness Notes`, unclosed fences, CRLF, +/- `harness_notes`, and legacy `sections_json = NULL`. |
| 11. The document agrees with itself | holds | Preserves canonical 5-section skill structure. |

---

## 8. Important #6 — Crash Matrix, Recovery Conflict Semantics & Rejection Crashpoints

1. **Invariant.** Recovery of an interrupted activation or rejection grant must transition pending work only from `PENDING_APPROVAL` and close superseded or conflicting grants deterministically as `base_head_conflict`.
2. **Sibling sweep.**
   - Removed nonexistent `owner_id` from `docs/design/sp3-restore-and-crash-matrix.md` and aligned `skill_activation_grants` columns; updated `docs/design/sp1-crash-table.md` count `53 -> 55` and added rows for `skill.reject.after_policy_before_reject_commit` and `skill.reject.after_reject_commit_before_grant_end`.
   - Registered the 2 rejection crashpoints in `src/superbrain/core/faults.py` (`KNOWN_CRASHPOINTS`: 55) and wired them into `reject_skill_op` (`src/superbrain/application/_skills_activate.py`).
   - Fixed `reconcile_pending_activations_op` and `_reconcile_reject_grant` (`_skills_activate.py`): activation recovery only calls `activate_pending_revision` when `rev.status is SkillStatus.PENDING_APPROVAL` and closes `base_head_conflict` if non-pending or activation returns non-activated; `_reconcile_reject_grant` mirrors the `PENDING_APPROVAL` guard and closes `base_head_conflict` otherwise.
   - Added subprocess `SP3CrashCase` entries in `tests/support/sp3_crash_cases.py` (`skill-reject@...`) and updated `tests/core/test_faults.py` and `tests/storage/test_crash_matrix.py`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Both new rejection crashpoints are executed via real subprocess crashes and recovered cleanly on restart. |
| 2. Restore, rollback and migration rewind state | holds | Epoch/trust-gen mismatches close grants as `invalidated_by_fence`. |
| 3. Old binaries, old data, version fences | holds | Pairs cleanly with `grant_action` in `POLICY_V10`. |
| 4. Every path to the same invariant | fixed here | Concurrent activation + rejection grants cannot promote a `REJECTED` revision or stall active grants. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Both `activate` and `reject` recovery check current `rev.status` symmetrically. |
| 6. Authority, identity and scope | holds | Reuses current policy/signer/epoch checks before touching revision status. |
| 7. Fail closed at limits and on the unknown | fixed here | Already-rejected/superseded grants close `base_head_conflict` with no state corruption. |
| 8. What actually left, and to whom | holds | Revision remains `REJECTED` on concurrent rejection win. |
| 9. The world outside the daemon | fixed here | Subprocess crash cases kill mid-operation cleanly via `SIGKILL`/process termination. |
| 10. Evidence and oracles | fixed here | `test_crash_matrix.py`, `test_faults.py`, and `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` (both crashpoints, concurrent activate+reject, idempotent 2nd recovery, nonce replay refusal). |
| 11. The document agrees with itself | fixed here | Crashpoint registry (`55`), `sp3_crash_cases.py`, `sp1-crash-table.md`, and `sp3-restore-and-crash-matrix.md` match 100%. |

---

## 9. Minor #1 (M1) — `SkillResourceInput.name` Schema Regex & Runtime Alignment

1. **Invariant.** Client-facing JSON Schema validation for skill resources must mirror the server path, reserved-filename, and control-character constraints enforced during normalization.
2. **Sibling sweep.**
   - Updated `schemas/mcp-tools-v2.json` (`SkillResourceInput.properties.name`): added strict multi-segment `pattern` (`^(?:[^/\\:\x00-\x1f\x7f]+)(?:/[^/\\:\x00-\x1f\x7f]+)*$`) and `allOf` `not` rules rejecting `.`/`..` segments, leading `..foo`, case-insensitive `SKILL.md`, and Win32 reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`) per segment, plus clarified schema-enforced vs server-enforced rules (`casefold()` duplicates, UTF-8 byte & closure caps) on `SkillResourceInput`, `SkillDraftInput.properties.resources`, and `SkillPatchInput.properties.resources`.
   - Checked `src/superbrain/core/_wire_skills.py`: `_WIN32_RESERVED` and path validation align with the schema rules, while Unicode `casefold()` duplicate checks stay server-side as documented.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Input wire schema validation. |
| 2. Restore, rollback and migration rewind state | not applicable | Input wire schema validation. |
| 3. Old binaries, old data, version fences | holds | Wire schema 2.0 remains backward-compatible for valid resource names. |
| 4. Every path to the same invariant | fixed here | Draft and patch inputs share `SkillResourceInput` `$ref` and parity tests. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Stateless schema check. |
| 6. Authority, identity and scope | holds | Blocks traversal, device names, and `SKILL.md` shadow resources at schema validation. |
| 7. Fail closed at limits and on the unknown | fixed here | Control chars (`\x00-\x1f\x7f`), `..foo`, `.`/`..`, `nul.txt`, `COM1`, and `skill.md` rejected consistently. |
| 8. What actually left, and to whom | holds | Accurately documents client- vs server-enforced boundaries. |
| 9. The world outside the daemon | holds | Prevents host-dependent reserved Win32 names across OS boundaries. |
| 10. Evidence and oracles | fixed here | `tests/contract/test_mcp_v2_schema.py` tests schema + `_wire_skills.py` runtime parity for both `submit_episode.skill_draft` and `submit_episode.skill_patch`. |
| 11. The document agrees with itself | fixed here | Schema `description` fields match runtime validator behavior. |

---

## 10. Important #7 (`I1/I2` & `I6` Oracle Gaps) — Real Recovery Fence & Restore-Stage Tests

1. **Invariant.** Automated tests must verify production staging reconciliation and recovery fence paths directly with real state rather than mocked proxies or skipped negative cases.
2. **Sibling sweep.**
   - Added `I1/I2` negative recovery fence cases in `tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`: disables `manual_submission_enabled` -> closes grant `invalidated_by_fence` with revision still `PENDING_APPROVAL`; modifies `repo_policy.owner_id` -> closes grant `invalidated_by_fence` with revision still `PENDING_APPROVAL`.
   - Replaced mocked `_compute_target_stage_rows` in `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` with real `SkillRestoreStageHook.on_stage_store` executing against real `i6-live.db` and `i6-stage.db` (reordered equivalent pins + unresolved losses -> `0` DB writes; resolved live loss `resolved_at IS NOT NULL` removes unresolved stage loss; single changed pin updates stage cleanly).
   - Checked `src/superbrain/storage/_skill_restore.py::SkillRestoreStageHook`: handles reordered rows with set/sort equivalence (`total_changes == before_chg`) cleanly without test doubles.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Recovery grants close deterministically when fenced; stage hook runs atomically inside staged restore tx. |
| 2. Restore, rollback and migration rewind state | fixed here | Real `on_stage_store` oracle covers no-op reordered rows, resolved loss pruning, and pin delta writes. |
| 3. Old binaries, old data, version fences | holds | Standard SP3 storage schema tables on stage and live DBs. |
| 4. Every path to the same invariant | fixed here | Covers both `manual_submission_enabled=False` and `owner_id` mismatch during `reconcile_pending_activations`. |
| 5. Concurrency, shutdown and cutoffs | holds | Fence invalidation runs inside policy authority checks before `activate_pending_revision`. |
| 6. Authority, identity and scope | fixed here | Ownership or repo policy revocation before crash recovery cannot promote pending skill revisions. |
| 7. Fail closed at limits and on the unknown | fixed here | Both negative fence conditions close the grant `invalidated_by_fence` leaving `PENDING_APPROVAL` intact. |
| 8. What actually left, and to whom | holds | Blocked pending revisions never enter active serving. |
| 9. The world outside the daemon | not applicable | Storage/policy test oracles. |
| 10. Evidence and oracles | fixed here | Zero mocks in `I6` stage hook oracle (`stage_db.total_changes` asserted directly); explicit `I1/I2` negative fence coverage. |
| 11. The document agrees with itself | holds | Matches `sp3-restore-and-crash-matrix.md` §1 recovery fence specification. |

---

## Verification & Behavioral Mutation Receipts (Bug-Proof Testing)

### Observed Check & Test Receipts
- **Ruff (`src/` + `tests/`):** `uv run ruff check src/ tests/` -> `All checks passed!`
- **Mypy (`src/`):** `uv run mypy src/` -> `Success: no issues found in 300 source files`
- **File size invariant (`src/**/*.py <= 600` lines):** `OVER_600: []` (`tests/architecture/test_imports.py` also passed).
- **Focused SP3 & Contract/Architecture Verification Batch (`105 passed in 71.19s`):**
  `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" tests/core/test_faults.py tests/contract/test_mcp_v2_schema.py tests/architecture/test_imports.py tests/storage/test_crash_matrix.py tests/storage/test_doctor_snapshot.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/integration/test_sp3_skill_delivery.py tests/application/test_kernel_send_attempts.py`
  -> **105 passed in 71.19s (0:01:11)**.
- **Schema-Updated Storage Regression Batch (`75 passed in 42.69s`):**
  `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" tests/storage/test_kernel_jobs.py tests/storage/test_policy_accounting.py tests/storage/test_dual_store_session_binding.py tests/storage/test_handoff_restore_and_epochs.py tests/storage/test_signer_and_layer2_authority.py tests/storage/test_kernel_migration.py tests/storage/test_kernel_revocation.py tests/storage/test_restore_epoch_and_expiry.py`
  -> **75 passed in 42.69s**.
- **Focused Remediation Verification Gate (post-final-edit, `50 passed in 59.51s`):**
  `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" tests/architecture/test_remediation_i2_os01.py tests/integration/test_sp2_i2_wheel_compat.py tests/storage/test_kernel_identity.py tests/storage/test_kernel_idempotency.py tests/integration/test_kernel_shim.py tests/integration/test_sp3_skill_usage.py "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"`
  -> **50 passed in 59.51s** (zero failures; resolves `os.name` lint, `(13, 10)` wheel/identity fences, and SP2-4 vs SP3-I7 conflict cleanly).
- **Schema-Updated Non-Outcome Storage Batch (`50 passed` earlier, and `test_kernel_idempotency.py` now passing in the 50-test gate above):**
  `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" tests/storage/test_i3_4_storage_regressions.py tests/storage/test_remediation_i2_t3_mirror_history.py tests/integration/test_sp2_5_production_wiring.py tests/integration/test_sp2_store_v7_shape_and_refs.py tests/integration/test_kernel_privacy_persistence.py` -> 50 passed alongside `test_kernel_idempotency.py` (earlier 1 `test_kernel_idempotency.py` case failed before the `dispatch.py:339` restoration and then passed in the 50-test gate above).

### Isolated Behavioral Mutation Receipts (4 Mutants Killed & Restored)

1. **Mutant 1 (C1 — `hold_live_store_snapshot_lock` in `src/superbrain/storage/_policy_skills_snapshot.py:190`):**
   - **Mutation:** Replaced `conn.execute("BEGIN IMMEDIATE")` with `pass` (disabling the canonical `brain.db` write-lock hold during DR snapshot verification & `policy.db` commit).
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1328` (`Failed: DID NOT RAISE BrainError`, `1 failed in 1.43s`).
   - **Restored & verified GREEN:** `1 passed in 12.37s`.

2. **Mutant 2 (Rejection `grant_action` — `reconcile_pending_activations_op` in `src/superbrain/application/_skills_activate.py:374`):**
   - **Mutation:** Replaced `raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"unknown skill grant_action {grant.grant_action!r}")` with `pass`.
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> **FAILED (KILLED)** at `tests/integration/test_sp3_skill_submission.py:2332` (`Failed: DID NOT RAISE BrainError`, `1 failed in 1.62s`).
   - **Restored & verified GREEN:** `1 passed in 3.55s`.

3. **Mutant 3 (I8 mixed ACK — `_verify_legacy_read_ack_hmac` in `src/superbrain/application/idempotency.py:102`):**
   - **Mutation:** Changed `if is_non_handoff: per_item_opts.append([(False, orig)]); continue` to `if is_non_handoff: return False`.
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" "tests/application/test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins"` -> **FAILED (KILLED)** at `tests/application/test_kernel_send_attempts.py:4033` (`AssertionError: submit_episode`, `1 failed in 0.50s`).
   - **Restored & verified GREEN:** `1 passed in 0.40s`.

4. **Mutant 4 (I10 `sections_json` — `SkillService._prepare_skill_patch` in `src/superbrain/application/skills.py:245`):**
   - **Mutation:** Bypassed `parent.sections` by unconditionally assigning `raw_sections = extract_sections(md_bytes.decode("utf-8"))`.
   - **Targeted run:** `uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r4-fixer" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> **FAILED (KILLED)** at `tests/integration/test_sp3_skill_submission.py:2167` (`AssertionError: assert 'Case A\n\n## Procedure\nStep 1' == 'Case A'`, `1 failed in 0.92s`).
   - **Restored & verified GREEN:** `1 passed in 3.33s`.
