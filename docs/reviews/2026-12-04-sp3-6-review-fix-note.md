# SP3-6 Independent Review Remediation — 3-Part Fix Notes (`C1–C5`, `I1–I7`, `M1–M4`)

Prepared in accordance with `skills/review-lens/SKILL.md` for independent re-verification of branch `execute_sprint_3_plan` (remediating findings raised against `de6b5d6..c20c37a` and re-verifying all 25 modified sealed entries for `.verification/task9-seal.json`).

---

## Critical Findings

### C1 — Shared `owner` head mutation & missing in-TX `base_ref == serving head` check on `skill_patch` / `variant_of`

1. **Invariant.** Any mutation derived from a broader-scope skill must fork into the caller's narrower repository scope without altering shared authority, and any revision patch must verify against live transactional state that its parent is active and still equals the serving head before committing a child revision.
2. **Sibling sweep.**
   - Checked `SkillService._prepare_skill_patch` and `SkillService._build_revision_effect` (`src/superbrain/application/skills.py`): fixed to always assign `SkillScope.PROJECT` when patching an `owner`-scoped parent, require `parent.status is SkillStatus.ACTIVE`, and enforce current serving head match in `_apply` -> `tx_create_revision` via `expected_base_head_ref`, `expected_base_scope`, and `expected_base_repo_key`.
   - Checked `SkillService._prepare_skill_draft` `variant_of` path (`src/superbrain/application/skills.py`): verified `variant_of` target is `SkillStatus.ACTIVE` (and closed-ref/resource clean), always forks into `SkillScope.PROJECT`, and enforces transactional `expected_base_head_ref` + `expected_base_variant_key` head-match + unique variant creation uniformly across low-risk and high-risk paths.
   - Checked `SkillStore.tx_create_revision` (`src/superbrain/storage/skills.py`) and `insert_revision_and_update_head` (`src/superbrain/storage/_skill_ops.py`): added `expected_base_head_ref`, `expected_base_scope`, `expected_base_repo_key`, and `expected_base_variant_key` transactional check raising `REVISION_CONFLICT` if a concurrent writer moved the head, plus derived fork/variant conflict verification.
   - Checked `SkillStore.create_and_activate_revision` (`src/superbrain/storage/skills.py`): administrative/test helper writes new root/head directly inside `KernelTx` (no client patch race).
   - Checked `activate_pending_in_tx` (`src/superbrain/storage/_skill_ops.py`, covered jointly under C5): re-checks `expected_base_ref` against `skill_heads` before advancing a pending revision to active head.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Revision insert, head update, and episode/evidence writes commit atomically in `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Head pointers and `skill_revisions` travel together in `brain.db` backup/restore snapshots. |
| 3. Old binaries, old data, version fences | holds | Schema v12 / writer_epoch fencing guards store writes. |
| 4. Every path to the same invariant | fixed here | Enforced across `_prepare_skill_patch`, `variant_of` check, `_build_revision_effect` in-TX callback, and `insert_revision_and_update_head`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent writers patching the same `base_ref` serialize in `BEGIN IMMEDIATE` `KernelTx` and the second writer fails closed with `REVISION_CONFLICT`. |
| 6. Authority, identity and scope | fixed here | Repo callers patching an `owner` skill always fork into `SkillScope.PROJECT`; shared `owner` head is unchanged. |
| 7. Fail closed at limits and on the unknown | holds | Rejects `pending_approval`, `dormant`, `rejected`, or superseded `base_ref` targets with `REVISION_CONFLICT`/`NOT_FOUND`. |
| 8. What actually left, and to whom | holds | Project fork carries its own `family_id` / `skill_ref` and never mutates cross-repo owner heads. |
| 9. The world outside the daemon | not applicable | Pure SQLite/CAS transactional invariant. |
| 10. Evidence and oracles | fixed here | Added owner-fork & concurrent-patch `REVISION_CONFLICT` tests in `tests/integration/test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches spec §8.8 & §20 Cases 82–83. |

---

### C2 — Marking superseded heads `dormant` breaks pinned historical revisions

1. **Invariant.** Advancing a variant's serving head must update only the head pointer while preserving prior non-idle revisions as `active` by reference so historical pins remain selectable, deliverable, and restorable.
2. **Sibling sweep.**
   - Checked `insert_revision_and_update_head` and `activate_pending_in_tx` (`src/superbrain/storage/_skill_ops.py`): removed `UPDATE skill_revisions SET status = 'dormant'` on head supersede.
   - Checked `list_active_candidates_sql` (`src/superbrain/storage/_skill_delivery_store.py`) and `_prefilter_skills` (`src/superbrain/domain/selection/local.py`): active historical pinned revisions now remain in candidate rows and pass `is_served_by_selection(item.status)` cleanly.
   - Checked `prepare_skill_get_artifact` and `render_skill_get_artifact` (`src/superbrain/application/_skills_delivery.py`), `prepare_skill_pin_op` (`src/superbrain/application/_skills_activate.py`), and `SkillRestoreStageHook._is_ref_active_and_readable` (`src/superbrain/storage/_skill_restore.py`): all see superseded-but-active pinned revisions as eligible unless explicitly revoked, quarantined, or unpinned.
   - Checked `docs/design/sp1-crash-table.md` L222–223: updated doc note so historical active revisions are described accurately (covered under M1).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Updating `skill_heads` without flipping old revisions occurs inside the same single `KernelTx`. |
| 2. Restore, rollback and migration rewind state | fixed here | `SkillRestoreStageHook` preserves valid historical pins across snapshot restores cleanly. |
| 3. Old binaries, old data, version fences | holds | Uses standard `SkillStatus.ACTIVE` / `DORMANT` enum values in store v12. |
| 4. Every path to the same invariant | fixed here | Fixed both low-risk direct advance and HIGH-risk `skill_activate` advance in `_skill_ops.py`. |
| 5. Concurrency, shutdown and cutoffs | holds | Concurrent pin read vs head advance sees `ACTIVE` historical ref consistently. |
| 6. Authority, identity and scope | holds | Pinned ref still respects repo scope, revocation, and quarantine checks. |
| 7. Fail closed at limits and on the unknown | holds | Explicitly idle `dormant`, `pending_approval`, `rejected`, `revoked`, and `quarantined` refs remain excluded. |
| 8. What actually left, and to whom | holds | Only the pinned `R1` or unpinned active head is served to authorized callers. |
| 9. The world outside the daemon | not applicable | Store state transition invariant. |
| 10. Evidence and oracles | fixed here | Replaced erroneous `DORMANT` assertion in `test_sp3_skill_submission.py` and added same-variant `skill_patch(adopt=False)` pinned-eligibility test in `test_sp3_skill_delivery.py`. |
| 11. The document agrees with itself | fixed here | Aligned `docs/design/sp1-crash-table.md` with O11 §3.2 (`revision cũ vẫn active theo ref`). |

---

### C3 — Resource `executable` loss on text-only `skill_patch` & denylist risk classifier gaps

1. **Invariant.** Security-relevant resource attributes must persist across every storage representation and inherit intact through patches, and risk classification must allow low-risk status only for explicitly verified plain-text formats with zero executable signals.
2. **Sibling sweep.**
   - Checked `StoredSkillResourceMeta` (`src/superbrain/storage/_skill_models.py`) and `resources_json` serialization/deserialization (`src/superbrain/storage/skills.py`, `src/superbrain/storage/_skill_delivery_store.py`): added `executable: bool = False` end-to-end (preserving backward decode default `False` for older fixture rows).
   - Checked `SkillService._prepare_skill_patch` (`src/superbrain/application/skills.py`): inherited resources preserve `meta.executable` on text-only patches (`resources is None`), ensuring HIGH risk stays HIGH.
   - Checked `classify_skill_risk` (`src/superbrain/domain/skills/classifier.py`): replaced partial denylist with O11 §3.3 strict plain-text allowlist (`{".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv"}`), strict UTF-8 / NUL-byte / executable binary magic checks (`MZ`, ELF, Mach-O, Wasm), and indirect execution patterns targeting resource names.
   - Checked `SKILL.md` / `decode_skill_resource_bytes` (`src/superbrain/core/_wire_skills.py`): wire decode rejects NUL/invalid UTF-8 on `utf-8` encoding and `classifier.py` classifies `base64` binary/NUL payloads as high risk cleanly.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Resource metadata JSON is written atomically alongside CAS holder rows in `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | `resources_json` inside `skill_revisions` snapshots retains `executable`. |
| 3. Old binaries, old data, version fences | holds | Reader treats missing `"executable"` key in legacy JSON as `False` safely. |
| 4. Every path to the same invariant | fixed here | Drafts, resource-replacing patches, and text-only patches all evaluate `classify_skill_risk` with preserved `executable`. |
| 5. Concurrency, shutdown and cutoffs | holds | Immutable revision rows; patches create new revisions without mutating prior rows. |
| 6. Authority, identity and scope | fixed here | High-risk executable/binary/indirect-exec skills cannot self-activate; they require HIGH `SKILL_ACTIVATE` approval. |
| 7. Fail closed at limits and on the unknown | fixed here | Unknown extensions, extensionless scripts, NUL/binary headers, and indirect script invocations all default to `RiskLevel.HIGH`. |
| 8. What actually left, and to whom | holds | High-risk `pending_approval` skills remain invisible to `prepare_task`, `search_knowledge`, and `get_artifact`. |
| 9. The world outside the daemon | not applicable | Daemon stores/classifies skill bytes in CAS without executing them. |
| 10. Evidence and oracles | fixed here | Added tests for `executable=True` text patch inheritance, `.dll` binary, extensionless script, and indirect `python3 refs/run.txt` in `test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches `docs/notes/2026-11-26-sp3-o11.md` §3.3. |

---

### C4 — DR lock, revocation, resource-quarantine, and pin-change bypasses across fresh & replay paths

1. **Invariant.** Every read, search, nomination, submission, outcome, and idempotent replay operation involving skills must re-evaluate current DR locks, skill revocations, closure and resource quarantines, and pin/fork eligibility from live state before returning results or accepting references.
2. **Sibling sweep.**
   - Checked `_render_delivery` (`src/superbrain/application/_handoff_render.py`) & `read_delivered_l0_items` (`src/superbrain/application/_skills_delivery.py`): `prepare_task` replay now checks live DR lock (`skills=[]`, emits `skill_revocation_history_unknown`) and re-filters revoked/quarantined (closure + resource) skills with 0 CAS reads.
   - Checked `prepare_skill_get_artifact` & `render_skill_get_artifact` (`src/superbrain/application/_skills_delivery.py`): both fresh and replay paths check DR lock BEFORE `no_longer_eligible` short-circuit (raising `CAPABILITY_UNAVAILABLE`), return `GetArtifactRedactedResult(status="redacted", reason="revoked"|"quarantined", resources=[])` with 0 CAS reads on revocation or closure/resource quarantine, and re-verify live pin changes and active project forks superseding owner defaults (`pin_changed` / `not_eligible`).
   - Checked `search_skills_readonly` (`_skills_delivery.py`), `prepare_skill_episode` (`application/skills.py`), `prepare_record_outcome` (`application/_skills_usage.py`), and `SkillStore.get_status_by_ref` / `_require_readable_revision` (`storage/skills.py`, `application/skills.py`): added DR lock checks (`CAPABILITY_UNAVAILABLE`) and resource-level quarantine + revocation checks.
   - Checked handoff delivery replay (`_handoff_render.py` `_render_artifact` / `_render_delivery` for `kind="handoff"`): existing handoff paths already re-check goal/agent quarantine and authorization.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Replay renders deterministically from committed descriptor + live policy checks. |
| 2. Restore, rollback and migration rewind state | fixed here | Post-restore DR locks immediately gate fresh AND replayed `prepare_task`, `search_knowledge`, `get_artifact`, `submit_episode`, and `record_outcome`. |
| 3. Old binaries, old data, version fences | holds | Uses existing v9 policy DR lock and v12 `SkillStore` schema. |
| 4. Every path to the same invariant | fixed here | Unified live DR/revocation/resource-quarantine/pin checks across all fresh and replay handlers. |
| 5. Concurrency, shutdown and cutoffs | holds | Re-reads live policy/store state at render time so policy changes after initial execution take effect immediately. |
| 6. Authority, identity and scope | fixed here | Revoked, quarantined, and project-fork-superseded skills cannot leak on cached idempotent replays. |
| 7. Fail closed at limits and on the unknown | fixed here | DR lock raises `CAPABILITY_UNAVAILABLE`; missing/unreadable/pending refs raise `NOT_FOUND`. |
| 8. What actually left, and to whom | fixed here | `get_artifact` redactions and DR-lock blocks perform 0 CAS reads and return empty `resources=[]`. |
| 9. The world outside the daemon | not applicable | Server-side CAS/SQLite policy enforcement. |
| 10. Evidence and oracles | fixed here | Verified via replay DR lock, `GetArtifactRedactedResult`, pin-change replay (`pin_changed`), and DR-lock `submit_episode`/`search_knowledge` assertions + behavioral mutation check. |
| 11. The document agrees with itself | holds | Matches spec §8.11, §20 Cases 86/99/100, and O11 §3.2 (`L101–112`). |

---

### C5 — Unwired startup activation reconciliation & incomplete `skill_activation_grants` authority fences

1. **Invariant.** Cross-store pending-to-active skill activation grants must persist every authority parameter (`trust_generation`, `expected_restore_epoch`, `signer_id`, target scope, `base_ref`, `intent_id`) in policy storage before committing, verify them fail-closed against live policy/store state before head advancement, and recover automatically on runtime startup and restore.
2. **Sibling sweep.**
   - Checked `daemon_entry.py` & `_daemon_restore.py` & `_daemon_handoff_factory.py`: wired `reconcile_skill_activations_for_runtime` into both daemon startup (`_open_owner_session`) and post-restore handoff rebinding (`_rebind_live`). (`open_runtime` stays a low-level storage handle opener without application-layer coupling so `lint-imports` boundaries hold, while daemon lifecycle callers run reconciliation immediately on boot and restore.)
   - Checked `_policy_skills_schema.py` & `_policy_skills.py`: added `expected_restore_epoch`, `signer_id`, `base_ref_json`, `intent_id` on `skill_activation_grants`, plus `stage_policy_restore_effects` / `carry_forward_skill_policy_from_live` retiring stale `'active'` grants from restored `policy.db` backups.
   - Checked `_skills_activate.py`: `activate_skill_op` checks DR lock, revocation, closure+resource quarantine, `skill_scope` & `skill_base_ref` digests in `approval.resource_digests`, and `subject_id = skill_activate.<id>.<ep>.<rev>`; `reconcile_pending_activations_op` checks DR lock, `grant.trust_generation == policy.trust_generation()`, `expected_restore_epoch == live_epoch`, signer still active (`is_signer_active`), revocation, closure+resource quarantine, and already-applied `intent_id` / active status idempotency before ending the grant.
   - Checked `_skill_ops.py`: `activate_pending_in_tx` records `intent_id` in `brain.db.applied_intents` and verifies `expected_base_ref` against `skill_heads`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Stranded `skill.activate.after_policy_before_head_commit` and `after_head_commit_before_grant_end` auto-reconcile at `daemon_entry.serve` startup and `_daemon_restore`. |
| 2. Restore, rollback and migration rewind state | fixed here | `restore_policy` retires stale `'active'` activation grants; `expected_restore_epoch` and `applied_intents` block replay across `restore_store` rewind. |
| 3. Old binaries, old data, version fences | holds | Policy v9 schema includes full columns and `applied_intents` exists in store schema. |
| 4. Every path to the same invariant | fixed here | Live `activate_skill_op`, cold daemon boot, and online `_daemon_restore` all run the same fenced reconciliation helper. |
| 5. Concurrency, shutdown and cutoffs | holds | `is_signer_active`, `trust_generation`, and `applied_intents` protect across restarts and interrupted commits. |
| 6. Authority, identity and scope | fixed here | `SKILL_ACTIVATE` approval digests now cryptographically bind both `skill_scope` and `skill_base_ref`. |
| 7. Fail closed at limits and on the unknown | fixed here | Mismatched `trust_generation`, `expected_restore_epoch`, revoked signer, DR lock, or quarantined resource ends/blocks activation rather than promoting unsafe skills. |
| 8. What actually left, and to whom | holds | Only cleanly approved & reconciled revisions become selectable heads. |
| 9. The world outside the daemon | not applicable | Cross-database durable two-phase state in local SQLite stores. |
| 10. Evidence and oracles | fixed here | Added wrong-`skill_scope`, wrong-`skill_base_ref`, base-head conflict, `restore_policy` stale grant retirement, and real `daemon_entry.serve` boot reconcile tests. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` (`L42-43`) & `docs/design/sp1-crash-table.md` (`L222-223`). |

---

## Important Findings

### I1 — `SubmitEpisodeSkillStoredResult` vs `OpaqueId` grammar (`:` forbidden)

1. **Invariant.** Runtime identifiers and warning tokens emitted in tool responses must conform strictly to the JSON Schema `$defs/OpaqueId` grammar verified against live integration responses.
2. **Sibling sweep.**
   - Checked `src/superbrain/application/skills.py`: changed `proposal_ref` from `skill_activate:...` (with `:`) to `f"skill_activate.{ref.skill_id}.{ref.revision_epoch}.{ref.revision}"`, matching `$defs/OpaqueId` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`).
   - Checked `src/superbrain/domain/skills/classifier.py`: changed `detect_project_content_p1_p5` warning codes to `P1_ABSOLUTE_PATH` .. `P5_HARNESS_PRIVATE_PATH` (matching `OpaqueId`).
   - Checked `src/superbrain/application/_skills_activate.py`: updated `expected_subj` on `SKILL_ACTIVATE` to `skill_activate.{skill_id}.{revision_epoch}.{revision}`.
   - Checked `schemas/mcp-tools-v2.json` and `tests/contract/test_mcp_v2_schema.py` / other SP3 response shapes (`ReadAckInput`, `GetArtifactResult`, `SearchKnowledgeResult`, `RecordOutcomeResult`): verified all response fields match `schemas/mcp-tools-v2.json` without loosening `$defs/OpaqueId`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Proposal ref format is deterministic and persisted in `skill_episode_outcomes`. |
| 2. Restore, rollback and migration rewind state | holds | Pure identifier string format in episode outcomes/approval subjects. |
| 3. Old binaries, old data, version fences | holds | Remains valid under `OpaqueId` constraint already in `mcp-tools-v2.json`. |
| 4. Every path to the same invariant | fixed here | Producer (`skills.py`, `classifier.py`), verifier (`_skills_activate.py`), and schema validator now agree. |
| 5. Concurrency, shutdown and cutoffs | holds | No change to concurrency semantics. |
| 6. Authority, identity and scope | holds | Proposal subject still binds `(skill_id, revision_epoch, revision)` uniquely. |
| 7. Fail closed at limits and on the unknown | holds | Length `<= 128` (`skill_activate.` + 36-char UUID + `.0.1` <= 60 chars) fits `OpaqueId` limit strictly. |
| 8. What actually left, and to whom | fixed here | Wire responses validate strictly under `Draft202012Validator`. |
| 9. The world outside the daemon | holds | External JSON Schema validators accept runtime output unmodified. |
| 10. Evidence and oracles | fixed here | Added `Draft202012Validator` validation of live `submit_episode` responses in `test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches `docs/notes/2026-11-26-sp3-o11.md` §3.7 code names and `schemas/mcp-tools-v2.json`. |

---

### I2 — `similar_skill_refs` leakage, missing `P4` warning, and `derive_family_id` collisions

1. **Invariant.** Similarity search and derived identifiers must isolate per-creation family identities, exclude own-family and unapproved/revoked/quarantined revisions, and emit complete P1–P5 sensitivity warnings without leaking cross-repo or host-private metadata.
2. **Sibling sweep.**
   - Checked `SkillStore.list_heads_in_scope` (`src/superbrain/storage/skills.py` / `_skill_delivery_store.py`): now filters `r.status = 'active'` only, excludes revoked / closure-quarantined / resource-quarantined revisions, and returns `(ref, family_id, summary)`.
   - Checked `find_similar_heads` (`src/superbrain/domain/skills/classifier.py`) and `_build_revision_effect` (`src/superbrain/application/skills.py`): passes and enforces `exclude_family_id`.
   - Checked `detect_project_content_p1_p5` (`classifier.py`): added `P4_INTERNAL_REF_OR_INCIDENT` (`task_id`, `delivery_id`, `PR #...`, `INC-...`, internal issue refs), RFC1918/email/`@corp`/UNC patterns, and corrected P1–P5 canonical enum names.
   - Checked `derive_family_id` (`classifier.py`): generates unique `new_id()` per root family rather than hashing titles across tenants/repos, and `next_revision_number` queries within that isolated `family_id`.
   - Checked `skill_pin` (`_skills_activate.py`) and `skill_families` writers (`_skill_ops.py`): each root `skill_draft` gets an independent `family_id` so two identical titles never clobber `skill_families` or start at `revision=2`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `family_id` generated before transaction and bound inside `KernelTx`. |
| 2. Restore, rollback and migration rewind state | holds | Unique UUID `family_id` preserves distinct families across backups cleanly. |
| 3. Old binaries, old data, version fences | holds | Accepts any opaque `family_id`. |
| 4. Every path to the same invariant | fixed here | Aligned `list_heads_in_scope`, `find_similar_heads`, `derive_family_id`, and `detect_project_content_p1_p5`. |
| 5. Concurrency, shutdown and cutoffs | holds | Two concurrent drafts with identical titles get independent `family_id`s with zero PK collision. |
| 6. Authority, identity and scope | fixed here | No cross-tenant `family_id` overlap or leakage of unapproved/revoked/quarantined heads in `similar_skill_refs`. |
| 7. Fail closed at limits and on the unknown | holds | Only clean, active, readable heads appear in `similar_skill_refs`. |
| 8. What actually left, and to whom | fixed here | Own family and unsafe revisions are stripped before response construction. |
| 9. The world outside the daemon | not applicable | Classification & SQLite metadata logic. |
| 10. Evidence and oracles | fixed here | Verified distinct `family_id` for same-title drafts, P4/P5 detection, and zero pending/self-ref leakage in `test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches `docs/notes/2026-11-26-sp3-o11.md` §3.4 & §3.7. |

---

### I3 — SkillUsage 5-level tracking (`submit_episode` ReadAcks, `explicit`/cross-delivery attribution, monotonicity, dedup, `os_name`)

1. **Invariant.** Each usage evidence level must be recorded at most once per underlying delivery/receipt with exact `(delivery_id, read_mode, os_name)` attribution, monotonic level progression, and deduplicated `applied_refs` across all submission channels.
2. **Sibling sweep.**
   - Checked `_handoff_prepare.py`, `send_attempts.py`, `_skills_usage.py`, and `_skill_usage_store.py`: wired `tx_record_episode_skill_read_acks` on `submit_episode`, deduplicated `read_ack` events via unique index `idx_skill_usage_events_read_ack_receipt` on `(served_receipt_id)` (`WHERE level = 'read_ack'`), preserved `delivery_id=None` on `explicit` acks, and validated `expected_delivery_id` on `record_projected_read_acks`.
   - Checked `record_skill_usage_event_in_db` (`_skill_usage_store.py`): enforced monotonic `skill_usage.level` update via SQL `CASE` (`nominated < served_only < read_ack < declared_applied < observed_behavior`).
   - Checked `prepare_record_outcome` (`_skills_usage.py`): deduplicated `applied_refs` prior to persistence.
   - Checked `_skill_schema.py`, `ports/os.py`, `adapters/os/__init__.py`, `ports/_skill_ports.py`, `storage/skills.py`: added `os_name` to `skill_deliveries`, `skill_usage`, and `skill_usage_events` fed cleanly through `PlatformTraits.platform` (via `adapters.os`), implemented `os_name` slicing in `query_skill_usage_breakdown_sql`, and switched `served_only` aggregation to `COUNT(DISTINCT a.delivery_id)`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All `submit_episode` / `record_outcome` usage writes commit in the same `KernelTx` as acks/outcomes. |
| 2. Restore, rollback and migration rewind state | holds | Usage tables and indexes live cleanly inside `brain.db` v12 snapshots. |
| 3. Old binaries, old data, version fences | holds | All new usage columns (`os_name`, `served_receipt_id`) ship inside SP3's `v12` schema migration. |
| 4. Every path to the same invariant | fixed here | Both `submit_episode` and `record_outcome` share idempotent receipt-deduped ReadAck usage recording. |
| 5. Concurrency, shutdown and cutoffs | holds | Unique index + `ON CONFLICT` prevent double-count races inside `KernelTx`. |
| 6. Authority, identity and scope | fixed here | Cross-delivery ReadAcks targeting a different delivery in the same task fail with `NOT_FOUND`. |
| 7. Fail closed at limits and on the unknown | holds | Rejects cross-delivery, unfinalized, or mismatched digest/revision receipts. |
| 8. What actually left, and to whom | holds | Usage breakdown slices accurately by `(harness_id, os_name, repo_id)` without leaking `explicit` reads into delivery funnel metrics. |
| 9. The world outside the daemon | fixed here | OS platform string read strictly inside `superbrain.adapters.os` via `PlatformTraits.platform` (`test_no_os_branching_outside_os_adapters` verified). |
| 10. Evidence and oracles | fixed here | Added tests covering all 6 sub-cases in `test_sp3_skill_usage.py`. |
| 11. The document agrees with itself | holds | Matches spec §8.9 and O11 §3.6. |

---

### I4 — DR reconciliation (`reconcile_skill_blocks`) & restore (`SkillRestoreStageHook`) missing identity, epoch, resource-quarantine, and corrupt-live-DB handling

1. **Invariant.** Cross-store DR lock reconciliation must verify store identity, live `restore_epoch`, and live `policy_revision`/`trust_generation` inside the policy write transaction, and store restore staging must validate full resource readability while recovering cleanly over a corrupt live database.
2. **Sibling sweep.**
   - Checked `reconcile_skill_blocks` (`src/superbrain/storage/_policy_skills.py`): verified `meta.store_id == self._store_id` (`IDENTITY_MISMATCH`), verified `read_restore_epoch(store) == base_restore_epoch` (`REVISION_CONFLICT`), and re-verified `policy_revision()`, `trust_generation()`, and active signer inside `self._authority_tx()`. Note: uses `_policy_accounting.py`'s exact `policy_revision()` formula (`intents + signers + locks + accounting_revision`).
   - Checked `SkillRestoreStageHook._is_ref_active_and_readable` and `_reconcile_live_pins_into_stage` (`src/superbrain/storage/_skill_restore.py`): added resource-level quarantine checks and `stage_dir / "cas"` blob existence checks across `resources_json`, and caught `(sqlite3.DatabaseError, BrainError)` when opening a corrupt `live_db_path` (stripping unverified snapshot pins cleanly when live DB cannot be read).
   - Checked `restore.py` (`check_store_restore_fences`): aligns cleanly with `target >= 3` corrupt-live-DB replacement policy.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Staging commits into temp stage dir before atomic swap; policy reconciliation commits atomically in `_authority_tx`. |
| 2. Restore, rollback and migration rewind state | fixed here | Resource quarantine/missing-blob pins strip cleanly with `skill_pin_losses`, and corrupt live `brain.db` no longer aborts `restore_store`. |
| 3. Old binaries, old data, version fences | holds | Reads `store/restore_epoch.json` and `meta.store_id` strictly using existing kernel layout helpers. |
| 4. Every path to the same invariant | holds | Only `reconcile_skill_blocks` unlocks DR skill blocks; only `SkillRestoreStageHook` stages pin reconciliation. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Re-checking `policy_revision()` and `trust_generation()` inside `_authority_tx()` closes the pre-TX TOCTOU window against concurrent `restore_policy` or signer revocation. |
| 6. Authority, identity and scope | fixed here | Rejects cross-store `store_id` (`IDENTITY_MISMATCH`) and stale `restore_epoch` (`REVISION_CONFLICT`). |
| 7. Fail closed at limits and on the unknown | fixed here | Unreadable live DB or missing CAS resource blob never preserves an unverified pin. |
| 8. What actually left, and to whom | holds | Only 100%-covered snapshots unlock serving for the matching store & epoch. |
| 9. The world outside the daemon | holds | Handles corrupted on-disk SQLite file headers cleanly. |
| 10. Evidence and oracles | fixed here | Added tests for corrupt live `brain.db`, quarantined-resource pin loss, wrong `store_id`, and wrong `restore_epoch` in `tests/storage/test_sp3_skill_restore.py`. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md`. |

---

### I5 — `render_episode_outcome` / `render_outcome_result` missing replay authz & `dispatch.py` conflict masking

1. **Invariant.** Every stored-result renderer and idempotency conflict masker must enforce identical principal ownership, `selected_scope`, and live policy permission checks on replay as on fresh execution.
2. **Sibling sweep.**
   - Checked `HandoffKernelDomain.render_stored` (`src/superbrain/application/handoff_service.py`): now passes `(principal, selected_scope)` to both `render_episode_outcome` and `render_outcome_result`.
   - Checked `SkillService.render_episode_outcome` (`application/skills.py`), `SkillStore.read_submission_outcome` (`storage/skills.py`), `SkillUsageServiceMixin.render_outcome_result` (`application/_skills_usage.py`), and `SkillUsageMixin.read_outcome_result` (`storage/_skill_usage_store.py`): storage readers return `(repo_id, principal_id, payload)` and application renderers check `principal_id == principal.principal_id`, `selected_scope`, and `self._policy.allows(principal, scope, action=...)`, raising `NOT_FOUND` on revocation or cross-scope replay.
   - Checked `KernelDispatcher._verify_retained_row` (`src/superbrain/application/dispatch.py`): added `"skill_episode_result"` alongside `"episode_result"` (`{"episode_result", "skill_episode_result"}`) so inaccessible episode conflict checks fail closed with `NOT_FOUND` before reporting `IDEMPOTENCY_CONFLICT`, while preserving SP2 `outcome_result` `IDEMPOTENCY_CONFLICT` on `selected_scope` switch.
   - Checked sibling renderers (`_render_delivery`, `_render_episode`, `render_skill_get_artifact`): already enforced `principal_id`, `selected_scope`, and `policy.allows`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Replay renders committed results only. |
| 2. Restore, rollback and migration rewind state | holds | Live `policy.allows` reflects post-restore policy state on replay. |
| 3. Old binaries, old data, version fences | holds | No wire or schema change needed; internal tuple return updated across caller/callee pair. |
| 4. Every path to the same invariant | fixed here | Aligned `render_episode_outcome`, `render_outcome_result`, and `dispatch._verify_retained_row` with existing handoff/artifact renderers. |
| 5. Concurrency, shutdown and cutoffs | holds | Re-reads live `policy` grants on each replay call. |
| 6. Authority, identity and scope | fixed here | Revoked `repo_grant` or switched `selected_scope` raises `NOT_FOUND` on retry. |
| 7. Fail closed at limits and on the unknown | fixed here | Unknown/inaccessible result kinds or missing scope fail closed with `NOT_FOUND`. |
| 8. What actually left, and to whom | fixed here | Previously committed `submit_episode` / `record_outcome` payloads cannot be re-read after privilege loss. |
| 9. The world outside the daemon | not applicable | In-daemon authz check over SQLite/policy state. |
| 10. Evidence and oracles | fixed here | Added wrong-scope & revoked-`repo_grant` replay `NOT_FOUND` assertions in `test_sp3_skill_submission.py` and `test_sp3_skill_usage.py`. |
| 11. The document agrees with itself | holds | Matches SP2/SP3 capability & replay privacy model (§8.11). |

---

### I6 — Offline selection (`harness_capabilities`, punctuation queries, continuity budget) & `L1` leakage

1. **Invariant.** Offline nomination/search must enforce harness capability compatibility, non-empty semantic token matches, and shared continuity token budgets, while level rendering emits strictly the requested level representation.
2. **Sibling sweep.**
   - Checked `nominate_skills_for_work_task` & `search_skills_readonly` (`src/superbrain/application/_skills_delivery.py`): now pass `harness_capabilities=harness_capabilities_for(harness_id)` to `select_local`.
   - Checked `select_local` (`src/superbrain/domain/selection/local.py`): when `require_positive_score=True` and `q_tokens` is empty (e.g., punctuation-only query `"???"`), returns empty selection immediately rather than nominating unrelated items.
   - Checked `render_skill_get_artifact` (`src/superbrain/application/_skills_delivery.py`) & `read_revision_content` (`storage/skills.py`): `level="L1"` calls with `include_resources=False` and returns `SKILL.md` only (`resources=[SKILL.md]`).
   - Checked `_prepare_work_task` (`src/superbrain/application/_handoff_prepare.py`): deducts packed continuity L0 `utf8_byte_v1_tokens` from the skill nomination budget.
   - Checked `search_knowledge` `limit <= 0` handling (`src/superbrain/core/wire.py`): rejects `limit <= 0` strictly (`INVALID_INPUT`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Nomination & selection run offline read-only before delivery write. |
| 2. Restore, rollback and migration rewind state | holds | Pure domain/read-path filtering. |
| 3. Old binaries, old data, version fences | holds | Honors existing `capabilities` JSON array cleanly. |
| 4. Every path to the same invariant | fixed here | Applied capability + punctuation + L1 level + continuity budget rules consistently across `prepare_task`, `search_knowledge`, and `get_artifact`. |
| 5. Concurrency, shutdown and cutoffs | holds | Budget and token calculations remain `O(candidates)` bounded (`40/40`, `<50ms`). |
| 6. Authority, identity and scope | holds | Harness capabilities restrict incompatible tools per registered harness ID. |
| 7. Fail closed at limits and on the unknown | fixed here | Empty tokens with positive match required -> `[]`; `limit <= 0` -> `INVALID_INPUT`. |
| 8. What actually left, and to whom | fixed here | `L1` omits L2 resource blobs cleanly. |
| 9. The world outside the daemon | not applicable | Pure offline computation and DB read. |
| 10. Evidence and oracles | fixed here | Added tests for `L1` SKILL.md-only, `limit=0` `INVALID_INPUT`, `"???"` empty search, `gpu_cluster` exclusion for `claude-code`, and tiny-budget truncation. |
| 11. The document agrees with itself | holds | Matches spec §8.6 (`L774`), §9 Step 2, and O11 §3.8. |

---

### I7 — Unguarded `SkillStore._read_conn()` inside active `KernelTx` write transactions

1. **Invariant.** Any database read performed while inside an open write transaction must execute on that transaction's connection rather than opening an external connection bypassing store lifecycle checks and snapshot isolation.
2. **Sibling sweep.**
   - Checked `SkillStore._read_conn` (`src/superbrain/storage/skills.py`) and `SkillUsageMixin._read_conn` (`src/superbrain/storage/_skill_usage_store.py`): ensured `self._store._check()` is invoked before opening readonly handles outside a TX.
   - Checked `_skill_ops.py` & `storage/skills.py`: added `db_of(tx)` helpers (`tx_read_head_row`, `tx_get_revision_by_ref`, `tx_get_pin`, `next_revision_number_in_tx`, `is_intent_applied_in_tx`) and replaced out-of-band `_read_conn()` calls inside `KernelTx` callbacks (`application/skills.py`, `application/_skills_activate.py`).
   - Audited all `SkillStore` methods called inside `_apply(tx)`: confirmed all transactional reads now receive `tx`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All reads and writes share one rollbackable SQLite transaction. |
| 2. Restore, rollback and migration rewind state | holds | Closed-store checks reject calls against closed/torn-down stores. |
| 3. Old binaries, old data, version fences | holds | Uses existing `KernelTx` / `db_of(tx)` contract. |
| 4. Every path to the same invariant | fixed here | Replaced every in-TX `SkillStore` read helper across `skills.py` and `_skills_activate.py` with `tx_*` variants. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Eliminates WAL snapshot split-brain between `tx` writes and separate RO connections. |
| 6. Authority, identity and scope | holds | Preserves identical scope/owner checks on TX connection. |
| 7. Fail closed at limits and on the unknown | fixed here | `_store._check()` fails closed if store was closed. |
| 8. What actually left, and to whom | not applicable | Internal SQLite connection hygiene. |
| 9. The world outside the daemon | not applicable | Internal SQLite handle invariant. |
| 10. Evidence and oracles | holds | Covered by SP3 submission, concurrency conflict, and pin suites running under WAL mode. |
| 11. The document agrees with itself | holds | Aligns with SP2 transactional conventions (`tx_get_pin` / `read_attempt_meta_in_tx`). |

---

## Minor Findings

### M1 — Sealed `docs/design/sp1-crash-table.md` accidental SP1 L208 edit & inaccurate C2/C5 note

1. **Invariant.** Sealed specification/design deliverables must preserve unrelated historical sections byte-for-byte and state shipped recovery behavior accurately.
2. **Sibling sweep.**
   - Checked `docs/design/sp1-crash-table.md`: restored L208 `logs/logs/brain.log.1` back to `logs/brain.log.1`, and updated L222–223 to state accurately that superseded revisions stay `active` by reference (C2) and that `reconcile_skill_activations_for_runtime` runs at daemon startup and post-restore (C5).
   - Checked `docs/design/sp3-restore-and-crash-matrix.md`: verified existing description matches `applied_intents`, DR lock, and pin-loss behavior.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1–10 | not applicable | Documentation-only edit; code behavior verified in C2 and C5 above. |
| 11. The document agrees with itself | fixed here | `sp1-crash-table.md` L208 restored untouched and L222–223 now match shipped code. |

---

### M2 — `ReadAckInput` rejects explicit JSON `"artifact_kind": null` inconsistency

1. **Invariant.** Wire validators must permit only the field types allowed by the canonical JSON Schema and reject explicit JSON `null` where a non-null type/constant is specified.
2. **Sibling sweep.**
   - Checked `ReadAckInput.from_dict` (`src/superbrain/core/_kernel_send_attempts.py`) and `extract_projected_read_acks` (`src/superbrain/application/send_attempts.py`): both now reject explicit `"artifact_kind": null` (`INVALID_INPUT`) whenever `"artifact_kind" in raw`.
   - Checked `"artifact_digest"` on `ReadAckInput`: already guarded cleanly when `"artifact_digest"` is present with `None`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1–3, 5–6, 8–9 | not applicable | Input validation rule on wire deserialization. |
| 4. Every path to the same invariant | fixed here | Both core wire parser (`_kernel_send_attempts.py`) and application projector (`send_attempts.py`) reject `"artifact_kind": null`. |
| 7. Fail closed at limits and on the unknown | fixed here | `"artifact_kind": null` raises `INVALID_INPUT`. |
| 10. Evidence and oracles | fixed here | Added negative assertion in `test_sp3_skill_usage.py`. |
| 11. The document agrees with itself | holds | Matches `HandoffReadAckInput` / `SkillReadAckInput` in `schemas/mcp-tools-v2.json`. |

---

### M3 — `validate_skill_patch` no-op contentless patches & closure size check

1. **Invariant.** Patch validators must reject patches specifying zero mutable content fields and check size bounds cleanly without masked conditions.
2. **Sibling sweep.**
   - Checked `validate_skill_patch` (`src/superbrain/core/_wire_skills.py`): now requires at least one key in `_MUTABLE_SKILL_PATCH_FIELDS`, rejecting contentless `{"base_ref": ..., "adopt": True}` or `{"base_ref": ..., "client_risk_hint": "low"}`, and cleanly checks `resource_bytes > MAX_CLOSURE_BYTES`. (Combined `SKILL.md + resources <= MAX_CLOSURE_BYTES` is enforced when building full closure in `skills.py`.)
   - Checked `parse_skill_patch` (`src/superbrain/domain/skills/model.py`): consistent with validated non-empty patch fields.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1–3, 5–6, 8–9 | not applicable | Wire validation boundary. |
| 4. Every path to the same invariant | fixed here | Wire layer rejects contentless patches before reaching domain/storage. |
| 7. Fail closed at limits and on the unknown | fixed here | No-op patch raises `BrainError(INVALID_INPUT)`. |
| 10. Evidence and oracles | fixed here | Verified via `noop_patch` negative test in `test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches spec §8.7 (`skill_patch`). |

---

### M4 — Strengthened SP3 verification & schema oracles (Lens #10)

1. **Invariant.** Automated tests must verify live tool outputs against canonical schemas and exercise failure, concurrency, restore, and replay branches without relaxing error/status assertions to fit implementation bugs.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py`: removed bogus `DORMANT` assertion, added `Draft202012Validator` validation of `submit_episode` outputs, added tests for owner fork, concurrent patch `REVISION_CONFLICT`, `executable` inheritance, `.dll`/extensionless/indirect-exec, `skill_scope`/`skill_base_ref`/base-head approval rejections, real `daemon_entry.serve` startup reconciliation, and `submit_episode` replay authz revocation.
   - Updated `tests/integration/test_sp3_skill_delivery.py`: strengthened `get_artifact` revocation/quarantine checks to assert `GetArtifactRedactedResult(status="redacted", resources=[])`, `L1` SKILL.md-only resources, `limit=0` `INVALID_INPUT`, punctuation-only `"???"` empty results, `same-variant adopt=False` pinned eligibility, `harness_capabilities` filtering (`gpu_cluster`), continuity token budget deduction, and DR/pin-change replay checks with 0 CAS reads.
   - Updated `tests/integration/test_sp3_skill_usage.py`: added tests for `submit_episode` ReadAck tracking, `explicit` ReadAck non-mutation of delivery ID, cross-delivery ReadAck `NOT_FOUND`, monotonic level preservation, `applied_refs` dedup, `"artifact_kind": null` rejection, `os_name` slicing, and `record_outcome` replay authz revocation.
   - Updated `tests/storage/test_sp3_skill_restore.py`: added corrupt live `brain.db` recovery, quarantined-resource pin stripping, `restore_policy` active grant retirement, and `reconcile_skill_blocks` `IDENTITY_MISMATCH`/`REVISION_CONFLICT` fence tests.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1–9 | not applicable | Test suite improvements covering the production invariants fixed in C1–C5 and I1–I7. |
| 10. Evidence and oracles | fixed here | All weakened/omitted oracles resolved; behavioral mutation check killed on DR-lock guard. |
| 11. The document agrees with itself | holds | Tests assert exact schema, error codes, and spec contracts. |

---

## SP3-6 Re-Audit Findings (`c20c37a..68746c2` -> Next HEAD)

### Re-Audit Important #1 — Stale `(11, 8)` / capability expectations & real restore/privacy regressions uncovered by full suite

1. **Invariant.** Every verification oracle across the repository must assert the shipped `(store=12, policy=9)` schema versions and shipped SP3 capabilities cleanly, and SP3 lifecycle hooks must introduce zero spurious writes or `PrivacyFilter` false positives on clean paths.
2. **Sibling sweep.**
   - Updated the 5 modified sealed files (`tests/integration/test_apply_backup_mode.py`, `tests/integration/test_kernel_privacy_persistence.py`, `tests/integration/test_sp2_i2_wheel_compat.py`, `tests/storage/test_kernel_revocation.py`, `tests/support/crash_cases.py`) and 12 additional sealed files flagged in re-audit (`tests/integration/test_capture_mcp_coexistence.py`, `tests/integration/test_cli_init_and_authority.py`, `tests/integration/test_doctor_cli.py`, `tests/integration/test_i3_wheel_e2e.py`, `tests/integration/test_kernel_daemon.py`, `tests/integration/test_sp2_5_production_wiring.py`, `tests/integration/test_sp2_store_v7_migration.py`, `tests/integration/test_sp2_store_v7_shape_and_refs.py`, `tests/storage/test_i3_4_storage_regressions.py`, `tests/storage/test_kernel_jobs.py`, `tests/storage/test_policy_accounting.py`, `tests/storage/test_remediation_i2_t3_mirror_history.py`), plus 4 additional sibling sealed suites caught during the full repository sweep (`tests/storage/test_doctor_snapshot.py`, `tests/storage/test_kernel_identity.py`, `tests/integration/test_kernel_shim.py`, `tests/integration/test_kernel_transport.py`).
   - Updated `tests/integration/test_kernel_daemon.py` (`test_get_job_uses_owner_scope`), `tests/integration/test_kernel_shim.py`, and `tests/integration/test_kernel_transport.py` so shipped SP3 tools (`search_knowledge` / `record_outcome`) run against live handlers while unimplemented SP5+ `request_improvement` asserts `capability_unavailable`.
   - Fixed real SP3 restore regression uncovered by `test_kernel_revocation.py:3550`: `SkillRestoreStageHook.on_stage_store` (`src/superbrain/storage/_skill_restore.py`) now skips empty `BEGIN IMMEDIATE` / `DELETE` transactions when both stage and live `brain.db` have zero `skill_pins`/`skill_pin_losses` rows, preserving byte-exact snapshots.
   - Fixed real SP3 privacy regression uncovered by `test_i3_wheel_e2e.py:821`: `SKILL_LOOP_RULE_TEXT` (`src/superbrain/adapters/harness_config/bootstrap_templates.py`) replaces slash-joined `search_knowledge/get_artifact` and `submit_episode/record_outcome` with `" and "` so bootstrap-staged `CLAUDE.md`/`AGENTS.md` CAS blobs do not trigger `PrivacyFilter` redaction during `privacy.rescan`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | No-op skip runs only when stage AND live databases both contain zero pin/loss rows. |
| 2. Restore, rollback and migration rewind state | fixed here | Restoring a current-version snapshot without pins/losses preserves byte-for-byte `brain.db` identity. |
| 3. Old binaries, old data, version fences | fixed here | Full migration and wheel-compat suites aligned with `(store=12, policy=9)`. |
| 4. Every path to the same invariant | fixed here | Swept all remaining `tests/adapters/`, `tests/domain/`, `tests/mcp/`, `tests/composition/`, `tests/application/`, `tests/storage/`, and `tests/integration/` suites. |
| 5. Concurrency, shutdown and cutoffs | holds | `on_stage_store` runs exclusively during offline/maintenance `restore_store` staging. |
| 6. Authority, identity and scope | holds | Capability checks in `test_kernel_daemon.py` remain enforced (`request_improvement` -> `capability_unavailable`). |
| 7. Fail closed at limits and on the unknown | fixed here | Corrupt live `brain.db` still fails `_live_pins_and_losses_empty` cleanly (`False`) and runs live-corrupt pin cleanup if stage has rows. |
| 8. What actually left, and to whom | fixed here | Bootstrap templates pass `PrivacyFilter` with 0 redactions (`OK ZERO REDACTIONS`). |
| 9. The world outside the daemon | holds | Installed wheel E2E `brain doctor` (`privacy.rescan`) passes cleanly end-to-end. |
| 10. Evidence and oracles | fixed here | Verified full repo directories plus `test_kernel_revocation.py` and `test_i3_wheel_e2e.py`. |
| 11. The document agrees with itself | holds | Matches SP3 version fence `(12, 9)` and §8.6-8.11 protocol docs. |

---

### Re-Audit Minor #1 — Pending `OWNER -> PROJECT` parent head validation & uniform `variant_of` conflict handling

1. **Invariant.** Pending revisions and deterministic variants derived from an active parent must fail creation or activation with `REVISION_CONFLICT` whenever any referenced parent serving head has moved or the derived variant head already exists, regardless of risk level.
2. **Sibling sweep.**
   - Updated `insert_revision_and_update_head` (`src/superbrain/storage/_skill_ops.py`), `SkillStore.tx_create_revision` (`src/superbrain/storage/skills.py`), `SkillStorePort.tx_create_revision` (`src/superbrain/ports/_skill_ports.py`), and `SkillService._prepare_skill_draft` / `_build_revision_effect` (`src/superbrain/application/skills.py`) to propagate `expected_base_scope`, `expected_base_repo_key`, and `expected_base_variant_key` on `variant_of` drafts, failing closed with `REVISION_CONFLICT` for both low-risk and high-risk duplicate `variant_of` creations.
   - Updated `activate_pending_in_tx` (`src/superbrain/storage/_skill_ops.py`) to verify not only the target `(rev.scope, rev.repo_key, rev.variant_key)` head, but also the parent `base_ref` status (`ACTIVE`) and serving head across `(base_rev.scope, base_rev.repo_key, base_rev.variant_key)` (closing the `OWNER -> PROJECT` pending fork race).
   - Checked siblings (`skill_patch`, `prepare_skill_pin_op`, `after_head_commit_before_grant_end` idempotent replay): all preserve exact semantics.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | `after_head_commit_before_grant_end` returns early once `rev.status is SkillStatus.ACTIVE` (via `intent_id` / active short-circuit). |
| 2. Restore, rollback and migration rewind state | holds | Standard transactional `skill_revisions` / `skill_heads` state. |
| 3. Old binaries, old data, version fences | holds | Uses default `expected_base_variant_key: str | None = None` compatible with callers. |
| 4. Every path to the same invariant | fixed here | Low-risk and high-risk `variant_of`, plus low-risk and pending `OWNER -> PROJECT` forks, enforce identical head checks. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent parent advance between pending submission and `skill_activate` is rejected inside `KernelTx` with `REVISION_CONFLICT`. |
| 6. Authority, identity and scope | holds | Derived forks/variants stay scoped to `SkillScope.PROJECT`. |
| 7. Fail closed at limits and on the unknown | holds | Missing or inactive `base_ref` raises `REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Conflicted revisions never become active heads. |
| 9. The world outside the daemon | not applicable | Pure SQLite storage/application invariant. |
| 10. Evidence and oracles | fixed here | Added duplicate low-risk `variant_of` and pending `OWNER -> PROJECT` race tests in `tests/integration/test_sp3_skill_submission.py`. |
| 11. The document agrees with itself | holds | Matches spec §8.8 head-conflict guarantees. |
