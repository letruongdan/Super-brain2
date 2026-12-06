# SP6 Parallel Work — Round-19 Codex CLI Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Audited Baseline vs Fix Commit:** Round-19 Codex CLI reviews (`AB` and `CD`) audited Round-18 snapshot `037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4` (`037bdcb3`) and reported **19 findings** across Stream C/D (`CD-R19-P1-1..P1-4`, `CD-R19-P2-1..P2-5`) and Stream A/B (`AB-R19-P1-1..P1-3`, `AB-R19-P2-1..P2-7`). All code, fixture, and regression-test fixes landed in Commit 1 `30a78e81cb9f014c324e0393737969bed4feaf74` (`30a78e81`), followed by docs-only synchronization in Commit 2 (`git diff 30a78e81..HEAD -- src/ tests/` empty).
- **Remediated Artifacts (`45` SP6 `.py` files, all `<= 500` lines):** [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py) (`221`), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py) (`496`), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) (`491`), [`public_bundle/__init__.py`](../../src/superbrain/domain/improvement/public_bundle/__init__.py) (`157`), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py) (`125`), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) (`500`), [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py) (`35`), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py) (`140`), [`proposal_gen/models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py) (`488`), [`proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py) (`443`), [`proposal_gen/__init__.py`](../../src/superbrain/domain/improvement/proposal_gen/__init__.py) (`95`), [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py) (`493`), [`holdout/_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py) (`252`), [`holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py) (`495`), [`holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (`499`), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (`481`), [`metrics/calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) (`499`), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py) (`387`), [`test_sp6_review_round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py) (`251`), strengthened existing suites (with `test_sp6_review_round7.py` untouched), stream design docs, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md).

---

## Stream C & D Findings (`CD-R19-P1-1..4`, `CD-R19-P2-1..5`)

### `CD-R19-P1-1`: Cold Restore Could Re-Enable Egress While Lost Security Markers Remained Unrecovered

#### 1. Invariant
Any cold policy-store restore without live state must keep security-marker re-verification latched until owner reconciliation supplies genuinely restored marker evidence whenever epochs were lost.

#### 2. Sibling Sweep
Audited [`restore_policy_store`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`sync_lock_security_hwm`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`verify_marker_recovery`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`restore_main_store`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`_require_export_ready`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py). Fixed: (1) added `sync_lock_security_hwm` (`__init__.py` export), (2) made `live_policy is None` cold restores set `security_markers_unverified=True` unconditionally (including `security_epoch_hwm == 0`) while keeping `restored.security_epoch = max(live, backup)` separate from `lock.security_epoch_hwm` so `epoch_regressed = policy.security_epoch < lock.security_epoch_hwm` survives cold restore, (3) preserved latches across `warm -> cold -> warm`, and (4) required `verify_marker_recovery` to verify both `security_markers_reverified` and `(epoch_regressed or supplied_recovery) => markers_changed` across all 4 revocation marker sets and quarantined digests in [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `sync_lock_security_hwm` updates lock HWM explicitly; pre-sync crashes also latch cold restore via `live_policy is None`. |
| 2. Restore, rollback and migration rewind state | fixed here | Separate `restored.security_epoch` vs `lock.security_epoch_hwm` preserves `epoch_regressed`; `cold -> warm` preserves latch. |
| 3. Old binaries, old data, version fences | holds | Reuses existing `POLICY_SCHEMA_VERSION=1` and `LOCK_SCHEMA_VERSION=1` without schema drift. |
| 4. Every path to the same invariant | fixed here | Stage, commit, pre-publish, readiness, and reconcile all honor `security_markers_unverified` and `epoch_regressed`. |
| 5. Concurrency, shutdown and cutoffs | holds | Monotonic `security_epoch` and `security_epoch_hwm` never decrement across repeated restores. |
| 6. Authority, identity and scope | holds | All recovered quarantine and revocation markers are bound into `reconcile_subject_id` and owner-signed `POLICY_CHANGE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Already-present backup markers with `markers_changed=False` fail closed with `ErrorCode.INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | holds | Export/staging remains blocked while `security_markers_unverified=True`. |
| 9. The world outside the daemon | holds | Cold loss recovery requires genuine new external marker restoration before unlocking publishing. |
| 10. Evidence and oracles | fixed here | Verified zero-HWM cold latch, no-op backup marker rejection, `warm -> cold -> warm`, and all 4 revocation marker recoveries (`M2` killed in `2.61s`). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §§5.1, 5.2, and 8. |

---

### `CD-R19-P1-2`: Reconciliation Could Lose or Misbind Source `SkillRef`s or Overwrite Intent IDs

#### 1. Invariant
Every reconciled export manifest entry must map unambiguously to an authoritative source `SkillRef` (or explicit revocation) bound into the owner's reconciliation approval without colliding with existing `export_id` keys.

#### 2. Sibling Sweep
Audited [`_index_known_records`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`reconcile_subject_id`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`reconcile_manifest_entry`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`collect_manifest_reconciliation`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), and [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py) alongside `sp6_public_bundle.py`, `revocation.py`, and `exporter.py`. Bound sorted `known_records` into `reconcile_subject_id`, failed closed (`INTEGRITY_FAILURE`) on unmapped unrevoked exported entries, resource-digest mismatches, many-to-one `PublicSkillId` candidate ambiguity in `match_known_export_records`, and existing `export_intents["reconciled-seq-*"]` collisions.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Reconciled intents preserve existing non-colliding `export_id`s and sequence order safely. |
| 2. Restore, rollback and migration rewind state | fixed here | Reconstructed `ExportIntentRecord` keeps authoritative `source_skill_ref` so post-reconcile `skill_ref` revocations match past bundles. |
| 3. Old binaries, old data, version fences | holds | Enforces `EXPORT_INTENT_SCHEMA_VERSION=1` and contiguous `1..expected_hwm` manifest sequences. |
| 4. Every path to the same invariant | fixed here | Both domain `_reconcile.py` and application `match_known_export_records` enforce 1-to-1 `PublicSkillId` resource parity. |
| 5. Concurrency, shutdown and cutoffs | holds | Rejects `reconciled-seq-*` key collisions instead of silently overwriting prior intent state. |
| 6. Authority, identity and scope | fixed here | Binds exact `known_records` into `reconcile_subject_id`; swapping candidates fails `APPROVAL_SUBJECT_MISMATCH`. |
| 7. Fail closed at limits and on the unknown | fixed here | Unmapped unrevoked skills and many-to-one candidates sharing a `PublicSkillId` raise `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | holds | Revocation calculation after reconciliation emits exact `PublicSkillId`s for every withdrawn source `SkillRef`. |
| 9. The world outside the daemon | fixed here | Prevents external manifest backfilling from minting synthetic unrevoked `reconciled-*` `SkillRef`s. |
| 10. Evidence and oracles | fixed here | Verified ambiguity, unmapped, subject-swap, collision, and post-reconcile revocation twins (`M3` killed in `3.52s`). |
| 11. The document agrees with itself | fixed here | Documented in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §§5.1, 5.2, and 8. |

---

### `CD-R19-P1-3`: Publish Could Emit Without Persistence Hook Confirmation and Report `"published"` When Unemitted

#### 1. Invariant
External bundle emission must never start without an explicit durable intent persistence callback, and outcomes must report unemitted writes honestly without transitioning to `EXPORTED`.

#### 2. Sibling Sweep
Audited [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`PublishLifecycleOutcome`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py) plus Stream C callers across `test_sp6_public_bundle_oracle.py`, `test_sp6_review_remediations.py`, and `round2/3/4/15`. Enforced `emit_fn is not None and on_intent_committed is None -> BrainError(ErrorCode.POLICY_UNAVAILABLE)` before pre-publish/emit, returned `completed=False` (`outcome="intent_committed_unemitted"`, status `MAYBE_EXPORTED`) when `emit_fn is None`, and added `on_export_completed` after `record_export_completed`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Requires `on_intent_committed` prior to `emit_fn`; invokes `on_export_completed` only after confirmed delivery. |
| 2. Restore, rollback and migration rewind state | holds | Unemitted and crashed bundles both retain `MAYBE_EXPORTED` intents and exported `PublicSkillId`s for revocation. |
| 3. Old binaries, old data, version fences | holds | Reuses `ExportIntentStatus.MAYBE_EXPORTED` / `EXPORTED` cleanly. |
| 4. Every path to the same invariant | fixed here | Domain `publish_approved_bundle` and app `publish_public_bundle_checked` enforce identical hook & status contracts. |
| 5. Concurrency, shutdown and cutoffs | holds | Intent sequence, lock HWM, and nonce burn commit before external I/O. |
| 6. Authority, identity and scope | holds | Requires valid signed `skill_publish` approval before `commit_export_intent`. |
| 7. Fail closed at limits and on the unknown | fixed here | `emit_fn` without `on_intent_committed` raises `POLICY_UNAVAILABLE` and never invokes `emit_fn`. |
| 8. What actually left, and to whom | fixed here | `emit_fn=None` emits zero bytes externally and reports `intent_committed_unemitted` instead of `published`. |
| 9. The world outside the daemon | fixed here | Guarantees zero unlogged external transmission if durability hook is missing. |
| 10. Evidence and oracles | fixed here | Verified ordered `[commit:maybe_exported, emit, done:exported]`, `emit_fn=None`, and hookless fail-closed (`M4` killed in `3.48s`). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §§5.1, 6, and 8. |

---

### `CD-R19-P1-4`: Stream D `apply_proposal` Accepted Generation-Matched or Grantless Apply Without Scoped `RecoveryGrant`

#### 1. Invariant
Phase-3 `apply_proposal` authority must come solely from a verified `apply_approval` or an active scoped `RecoveryGrant` matching `(proposal_id, subject_id, action, recovery_scope, trust_generation)`.

#### 2. Sibling Sweep
Audited [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py), [`proposal_gen/models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py), [`proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py), [`sp6_proposals.py`](../../src/superbrain/application/sp6_proposals.py), and checked [`storage/proposals.py`](../../src/superbrain/storage/proposals.py) / [`review_apply.py`](../../src/superbrain/application/review_apply.py) callers (updated `round2.py` / `round19_cd.py` cleanly). Replaced generation-only bypass and missing dynamic-grant branch with `RecoveryGrant`, `issue_recovery_grant`, and `validate_apply_grant_binding` rejecting `apply_approval is None and recovery_grant is None` with `"apply_approval_or_grant_required"`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `RecoveryGrant` binds explicit `journal_id` alongside Phase-3 apply intent. |
| 2. Restore, rollback and migration rewind state | holds | Rejects stale `recovery_grant.trust_generation != policy.trust_generation` (`recovery_grant_inactive_or_stale`). |
| 3. Old binaries, old data, version fences | holds | Enforces `SUPPORTED_RISK_POLICY_VERSIONS` across grant and approval apply paths. |
| 4. Every path to the same invariant | fixed here | Static checkout paths and dynamic `c6` paths (`skill_activate`, `skill_promote`, `skill_publish`) use one authority check. |
| 5. Concurrency, shutdown and cutoffs | holds | Inactive grants (`active=False` or `grant_active=False`) reject fail closed. |
| 6. Authority, identity and scope | fixed here | Rejects bare `grant_trust_generation` and checks `proposal_id`, `subject_id`, `action`, and `recovery_scope`. |
| 7. Fail closed at limits and on the unknown | fixed here | Grantless calls fail closed (`apply_approval_or_grant_required`) on both static and dynamic branches. |
| 8. What actually left, and to whom | holds | Returns static error reason codes only. |
| 9. The world outside the daemon | holds | Prevents Phase-3 mutation without durable journal recovery binding or live approval. |
| 10. Evidence and oracles | fixed here | Verified bare generation, missing dynamic grant, 6 tampered `RecoveryGrant` axes, and positive scoped twin (`M5` killed in `3.86s`). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) §§1, 3, and 6. |

---

### `CD-R19-P2-1`: Readiness and `commit_export_intent` Diverged From Staging/Publish Fences

#### 1. Invariant
Readiness inspection, bundle staging, intent commit, and pre-publish verification must enforce identical policy/HWM skew fences and multi-skill internal-token leak boundaries.

#### 2. Sibling Sweep
Audited [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py), [`is_export_reconcile_required`](../../src/superbrain/application/_sp6_bundle_helpers.py), [`_require_export_ready`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and [`commit_export_intent`](../../src/superbrain/domain/improvement/public_bundle/revocation.py). Shared `is_export_reconcile_required` across readiness/domain boundaries, added `policy.security_epoch < lock.security_epoch_hwm` to `commit_export_intent`, and added a combined multi-skill internal-ref leak pass appending `("__bundle__", "internal_ref_leak")` in readiness regardless of candidate order.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Direct `commit_export_intent` checks full lock HWMs before committing `MAYBE_EXPORTED`. |
| 2. Restore, rollback and migration rewind state | fixed here | `is_export_reconcile_required` and `commit_export_intent` both catch `security_epoch < lock.security_epoch_hwm` skew. |
| 3. Old binaries, old data, version fences | holds | Enforces `POLICY_SCHEMA_VERSION` and `LOCK_SCHEMA_VERSION` at readiness and commit. |
| 4. Every path to the same invariant | fixed here | Readiness (`inspect_public_bundle_readiness`), `commit_export_intent`, `stage_public_bundle`, and `verify_pre_publish` agree. |
| 5. Concurrency, shutdown and cutoffs | holds | Readiness rejects combined leaks in both `[A, B]` and `[B, A]` orderings. |
| 6. Authority, identity and scope | holds | Blocks bundle cross-contamination referencing sibling internal `skill_id`s. |
| 7. Fail closed at limits and on the unknown | fixed here | Any HWM skew or bundle-wide token leak marks `ready_for_staging=False`. |
| 8. What actually left, and to whom | fixed here | Pre-flight readiness matches exact bundle-level `scan_for_internal_leaks` token union. |
| 9. The world outside the daemon | holds | Prevents preflight from greenlighting a bundle that cross-leaks internal refs. |
| 10. Evidence and oracles | fixed here | Tested both `[A, B]`/`[B, A]` orders, HWM skew readiness, and direct `commit_export_intent` rejection in [`round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py). |
| 11. The document agrees with itself | fixed here | Documented in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §§6 and 8. |

---

### `CD-R19-P2-2`: Diagnostic DTOs Could Echo Blocked Destinations or Assert `leak_scan_passed=True` Without Scanning

#### 1. Invariant
Diagnostic operation DTOs must strip destinations rejected by destination/privacy validation and must set `leak_scan_passed=True` only after scanning the actual observed manifests.

#### 2. Sibling Sweep
Audited [`_safe_rejected_dest`](../../src/superbrain/application/sp6_public_bundle.py), [`is_text_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py), [`are_observed_manifests_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py), and [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py) plus `stage_public_bundle_for_approval` and `publish_public_bundle_checked`. Ensured `_safe_rejected_dest` returns `None` when `target_destination` fails destination or privacy checks (retaining sanitized `None` on blocked staging DTOs), and made `reconcile_public_bundle_history` execute `are_observed_manifests_privacy_clean` before setting `leak_scan_passed` or reflecting observed destinations/IDs.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pure DTO reporting wrapper preserves underlying domain transaction outcome. |
| 2. Restore, rollback and migration rewind state | holds | Dirty historical manifests discovered during reconcile are flagged accurately. |
| 3. Old binaries, old data, version fences | holds | Preserves existing DTO schemas while ensuring accurate boolean/optional fields. |
| 4. Every path to the same invariant | fixed here | Staging, publishing, and reconciliation DTOs share privacy-validated destination & `leak_scan_passed` checks. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear scans reuse bounded SP1 `PrivacyFilter` + `scan_for_internal_leaks`. |
| 6. Authority, identity and scope | holds | Blocks secret-bearing registry destinations from leaking into report outputs. |
| 7. Fail closed at limits and on the unknown | fixed here | Unsafe destinations collapse to `destination=None`; dirty observed manifests set `leak_scan_passed=False` and omit `destination`/`public_skill_ids`. |
| 8. What actually left, and to whom | fixed here | Secret tokens in blocked destinations or reconciled manifests never propagate into serialized DTO telemetry. |
| 9. The world outside the daemon | holds | Avoids re-exposing secret external registry strings in downstream logs/dashboards. |
| 10. Evidence and oracles | fixed here | Tested blocked token destination (`destination is None`) and dirty-manifest reconcile DTO (`leak_scan_passed is False`, empty IDs). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §§6 and 8. |

---

### `CD-R19-P2-3`: Stream C/D `skill_publish` Contract Parity Across Ledger, Stream D Matrix, and Models

#### 1. Invariant
Documentation describing Stream C and Stream D `skill_publish` gates must accurately state each stream's bound subject, `resource_digests`, target/Q25 helpers, and emitted outcome.

#### 2. Sibling Sweep
Checked [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.1 (`L246`), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) §2 row `c6-dynamic-publish-public` (`L48`) & §3 (`L62, L66`), [`proposal_gen/generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py), [`proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py), and [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py) (`normalize_bundle_rel_path`). Corrected `c6-dynamic-publish-public` in Stream D's matrix to state Stream D binds `subject_id=skill.full_ref` + `resource_digests` (`skill_scope`) + `project_content_clean=True` + Q25 target check (`skill_head_updated=True`) distinctly from Stream C `verify_pre_publish` bundle egress, and updated Ledger §5.1 to reflect Stream C's actual `normalize_bundle_rel_path` use of `assert_not_skill_or_internal_target(_VIRTUAL_TARGET_ROOT, normalize_proposal_rel_path(rel_path))` (without Stream D's `TargetSpec` checkout drift or `project_content_clean`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Correctly distinguishes Stream D store-head activation from Stream C `MAYBE_EXPORTED` egress ledger. |
| 2. Restore, rollback and migration rewind state | holds | Preserves distinct epoch/generation bindings per stream. |
| 3. Old binaries, old data, version fences | holds | Stream-specific schema/policy version rules documented without conflation. |
| 4. Every path to the same invariant | holds | Both `skill_publish` implementations remain intentionally scoped to their respective layers. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation contract alignment. |
| 6. Authority, identity and scope | fixed here | States exact `subject_id` (`skill.full_ref` vs `skill_publish_subject_id`) and `resource_digests` contents per stream. |
| 7. Fail closed at limits and on the unknown | holds | Preserves Stream C fail-closed Q25 virtual-root path check inside `normalize_bundle_rel_path`. |
| 8. What actually left, and to whom | holds | Distinguishes Stream D boolean `project_content_clean=True` from Stream C full `PrivacyFilter` + `scan_for_internal_leaks`. |
| 9. The world outside the daemon | holds | Clarifies Stream C's `_VIRTUAL_TARGET_ROOT` relative path normalization vs Stream D checkout targets. |
| 10. Evidence and oracles | fixed here | `test_sp6_proposal_oracle.py` and `test_sp6_public_bundle_oracle.py` pass against updated docs. |
| 11. The document agrees with itself | fixed here | Reconciled [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.1. |

---

### `CD-R19-P2-4`: Ledger Overstated Parity Scope and Stream C Direct vs Derived Revocation Isolation

#### 1. Invariant
Every claimed invariant parity or single-guard isolation oracle must directly assert the exact fields or revocation mechanism claimed without masking via earlier checks or `case_id` collisions.

#### 2. Sibling Sweep
Checked [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) (`L444-448`), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py), [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). Moved `SKILL_REVOKED` check ahead of `REVOCATION_LIST_STALE` inside `verify_pre_publish` (`exporter.py`), replaced the self-revoked candidate in `round19_cd.py` with a cross-source duplicate `PublicSkillId` witness (`sk-orig-d` revoked after exporting `dup-pub`, staging `sk-twin-d` before revocation -> verifying BOTH `stage_public_bundle` and `verify_pre_publish` raise exact `RejectCode.SKILL_REVOKED` while `derived_pol.revoked_public_ids` is empty), tightened `direct_pol` to assert exact `RejectCode.SKILL_REVOKED`, and upgraded `test_sp6_proposal_oracle.py` to assert duplicate-free `case_id` + exact per-case `open_decisions` set parity (aligning Ledger §2 & §5.1).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Revoked previously-exported `PublicSkillId`s block new exports even under distinct internal `skill_id`s. |
| 2. Restore, rollback and migration rewind state | holds | Preserves append-only revocation semantics across `skill_id`, `SkillRef`, and `PublicSkillId`. |
| 3. Old binaries, old data, version fences | holds | Enforces `manifest_version` and `RevocationReasonCode` consistently. |
| 4. Every path to the same invariant | fixed here | `verify_pre_publish` prioritizes `SKILL_REVOKED` ahead of `REVOCATION_LIST_STALE` for both direct and computed revocations. |
| 5. Concurrency, shutdown and cutoffs | holds | Duplicate `case_id` assertions fail before dict aggregation in `test_sp6_proposal_oracle.py`. |
| 6. Authority, identity and scope | fixed here | Cross-source `PublicSkillId` revocation isolation tests derived vs direct revocation keys independently. |
| 7. Fail closed at limits and on the unknown | holds | Rejects both direct and derived revocations without falling back to `REVOCATION_LIST_STALE`. |
| 8. What actually left, and to whom | holds | Blocks re-export of revoked public skill content even under a renamed internal `skill_id`. |
| 9. The world outside the daemon | holds | Protects public registry namespace consistency across internal candidate aliases. |
| 10. Evidence and oracles | fixed here | Mutating `expected_revs` to `policy.revoked_public_ids` (`M1`) fails cleanly in `2.70s` (`REVOCATION_LIST_STALE is not SKILL_REVOKED`). |
| 11. The document agrees with itself | fixed here | Updated Ledger §2 & §5.1 to state exact Stream D `open_decisions` set parity + unique `case_id` checks. |

---

### `CD-R19-P2-5`: Verification Receipts Lacked Doc Blob Pins and Complete Reproduction Metadata

#### 1. Invariant
Verification and mutation receipts must pin the exact code commit, doc blob SHAs, Python/runner environment, command arguments, wall-clock duration, and observed failure/pass counts needed for deterministic reproduction.

#### 2. Sibling Sweep
Checked [`docs/reviews/2026-12-06-sp6-round15-fix-notes.md`](2026-12-06-sp6-round15-fix-notes.md), [`2026-12-06-sp6-round16-fix-notes.md`](2026-12-06-sp6-round16-fix-notes.md), [`2026-12-06-sp6-round18-fix-notes.md`](2026-12-06-sp6-round18-fix-notes.md), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §6 (historical round fix-notes retained verbatim as history; Round-19 fix notes and Ledger §6 upgraded to full reproducible receipts). Recorded Commit-1 SHA (`30a78e81cb9f014c324e0393737969bed4feaf74`), pre-Commit-2 `git hash-object` blob SHAs for all 4 stream design docs, full commands with portable `$TEMP/...` cache paths, wall-clock timings, `PRE_FIX_RED` on `037bdcb3:src`, and all 9 isolated mutations `M1..M9` (`M9` `extra[:512]` included with exact command).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Provenance & audit receipt discipline. |
| 2. Restore, rollback and migration rewind state | holds | Pins `037bdcb3:src` baseline and `30a78e81` fix commit explicitly. |
| 3. Old binaries, old data, version fences | fixed here | Pins Python 3.14.3, `Windows-11-10.0.26300-SP0`, and exact design-doc blob SHAs via `git hash-object`. |
| 4. Every path to the same invariant | holds | Both pre-fix RED and all 9 single-guard mutations verified without workspace edits. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Offline receipt documentation. |
| 6. Authority, identity and scope | holds | Explicitly separates Commit-1 (`src/`, `tests/`) from Commit-2 (`docs/` only). |
| 7. Fail closed at limits and on the unknown | holds | All non-zero exit codes throw/fail loudly in gate wrappers. |
| 8. What actually left, and to whom | holds | All commands use portable `$TEMP/...` paths with zero machine-local absolute user paths. |
| 9. The world outside the daemon | not applicable | Local verification logs. |
| 10. Evidence and oracles | fixed here | Full 4-gate + `PRE_FIX_RED` + `M1..M9` receipts recorded below and synced to Ledger §6. |
| 11. The document agrees with itself | fixed here | All cited counts (`45` `.py`, `15` test files, `103 passed`, `4` doc blob SHAs) match `git` & tool outputs. |

---

## Stream A & B Findings (`AB-R19-P1-1..3`, `AB-R19-P2-1..7`)

### `AB-R19-P1-1`: Deactivated Task Lesson Reactivated on Later Delivery and Evaluator Missed Sequence Chronology

#### 1. Invariant
Once a `(task_id, lesson_ref)` candidate is inactive on a task, subsequent deliveries in the same task must keep it `INELIGIBLE_INACTIVE` (`delivered=False, in_denominator=False`), and mixed batch observations must satisfy `max(randomized.delivery_sequence) < min(inactive.delivery_sequence)`.

#### 2. Sibling Sweep
Audited [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`DeliveryHoldoutRecord`](../../src/superbrain/domain/measurement/holdout/models.py), [`HoldoutTrialObservation`](../../src/superbrain/domain/measurement/holdout/models.py), [`audit_batch_delivery_consistency`](../../src/superbrain/domain/measurement/holdout/_classify.py), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`round15/16/19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py). Added sticky `_task_inactive_refs` per `(task_id, ref)` across Option (i) and (ii) (preserving zero carryover on subsequent `t2` after `HOLDOUT -> INACTIVE -> ACTIVE(clamped)`), added monotonic optional `delivery_sequence`, and required `max(rand_seqs) < min(inact_seqs)` with non-`None` sequences in `evaluator.py` (updating lawful deactivation twins in `round15/16`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Idempotent replay preserves exact emitted `delivery_sequence` and clamped assignments. |
| 2. Restore, rollback and migration rewind state | holds | `_task_inactive_refs` keys on full 4-tuple `LessonRef` (`revision_epoch` safe). |
| 3. Old binaries, old data, version fences | holds | Optional `delivery_sequence: int \| None = None` stays backward-compatible unless randomized + inactive coexist. |
| 4. Every path to the same invariant | fixed here | Enforced identically across Option (i) focal/non-focal selection, Option (ii), and batch evaluation. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Sticky tracking persists across intervening tasks (`t-mid`); monotonic `_delivery_seq` anchors chronology. |
| 6. Authority, identity and scope | holds | Scoped per `(task_id, lesson_ref)`; reactivated clamps report `consistent_with_prior_task_delivery=False`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing (`None`) or inverted/equal `delivery_sequence` between randomized and `INELIGIBLE_INACTIVE` fails `inconsistent_task_assignment`. |
| 8. What actually left, and to whom | holds | Clamped `INELIGIBLE_INACTIVE` records force `delivered=False` and `carryover_detected=False`. |
| 9. The world outside the daemon | not applicable | Pure in-memory simulator & evaluator. |
| 10. Evidence and oracles | fixed here | Tested Option (i)/(ii) across seeds `1, 2, 3, 7`, `t-mid`, zero `t2` carryover, missing/inverted seq RED, and lawful twin (`M6` killed in `2.77s`). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #4 & #10. |

---

### `AB-R19-P1-2`: Delivery Consistency Missed Cross-Lesson Metadata, Global `COMPLETE` Outcomes, and Duplicate `delivery_id`s

#### 1. Invariant
Every `delivery_id` must identify one unique request payload with identical delivery envelope metadata `(task_id, seed, policy_version, policy_mode, prepare_task_mode)` across all lessons, and every `WORK` `COMPLETE` observation for a `task_id` must agree on terminal outcome.

#### 2. Sibling Sweep
Audited [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`audit_batch_delivery_consistency`](../../src/superbrain/domain/measurement/holdout/_classify.py), and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Added global `_emitted_delivery_ids` to reject non-idempotent reuse of any emitted `delivery_id` across distinct `WORK` or `DISCOVER` requests with `IDEMPOTENCY_CONFLICT` (while keeping `idempotency_key` replay intact), checked global per-`delivery_id` 5-field envelopes across all `LessonRef`s, and checked global per-`task_id` `WORK` `COMPLETE` outcome agreement across lessons & deliveries (`conflicting_task_outcomes`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Retry replays preserve emitted `delivery_id`; distinct `WORK`/`DISCOVER` calls reusing `delivery_id` raise `IDEMPOTENCY_CONFLICT`. |
| 2. Restore, rollback and migration rewind state | holds | Option (ii) multi-lesson sharing same `(task_id, delivery_id)` stays valid iff envelope and terminal outcomes match. |
| 3. Old binaries, old data, version fences | holds | Enforces uniform `policy_version`, `policy_mode`, and `seed` on every delivery envelope. |
| 4. Every path to the same invariant | fixed here | Simulator pre-check + `audit_batch_delivery_consistency` enforce envelope & task-outcome parity across Option (i)/(ii). |
| 5. Concurrency, shutdown and cutoffs | holds | Order-independent batch audit over all `deliv_envelopes` and `task_complete_outcomes`. |
| 6. Authority, identity and scope | holds | Blocks cross-lesson mixing of `WORK` and `DISCOVER` inside a single `delivery_id`. |
| 7. Fail closed at limits and on the unknown | fixed here | Conflicting cross-lesson `seed`/`policy_version`/`policy_mode`/`prepare_task_mode` or `COMPLETE` outcomes fail causal validity. |
| 8. What actually left, and to whom | holds | Mixed `HOLDOUT` + `delivered=True` under conflicting envelopes still flags `"holdout_item_delivered"`. |
| 9. The world outside the daemon | not applicable | Pure in-memory validation. |
| 10. Evidence and oracles | fixed here | Tested all 4 envelope mismatches, cross-lesson conflicting `COMPLETE` outcomes, and simulator dup `WORK`/`DISCOVER` `delivery_id` (`M7` killed in `3.31s`). |
| 11. The document agrees with itself | fixed here | Documented in [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #1 & #4. |

---

### `AB-R19-P1-3`: `skill_patches` Redaction Exemption Borrowed Nominations Across Repo/Harness/OS Slices

#### 1. Invariant
A task-level redaction blocks every `skill_patches` record for that redacted skill unless a valid work nomination exists for that exact `(task_id, skill_ref.key(), repo_id, harness_id, os_name)` slice.

#### 2. Sibling Sweep
Audited [`compute_metrics_oracle`](../../src/superbrain/domain/measurement/metrics/calculator.py) across `deliveries`, `send_receipts`, `read_acks`, `agent_claims`, `observed_skill_uses` (already checked full 6-tuple `_is_nom_bound` against slice context), and `skill_patches`. Upgraded `valid_nom_task_refs` from `(d.task_id, ref.key())` to 5-tuple `(d.task_id, ref.key(), d.repo_id, d.harness_id, d.os_name)` matching each slice's grouping key `(repo_id, harness_id, os_name)`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Order of `d_nom` and `d_red` records yields identical redaction filtering (`order` permutations tested). |
| 2. Restore, rollback and migration rewind state | holds | 5-tuple includes `ref.key()` (`skill_id, revision_epoch, revision, digest`). |
| 3. Old binaries, old data, version fences | holds | Preserves `SkillPatchEventRecord` and `SkillSliceUsage` schemas. |
| 4. Every path to the same invariant | fixed here | Aligns `skill_patches` slice scoping with `_is_nom_bound`-gated `observed_skill_uses` & `send_receipts`. |
| 5. Concurrency, shutdown and cutoffs | holds | `calculator.py` remains `499 <= 500` lines with $O(1)$ set lookup. |
| 6. Authority, identity and scope | fixed here | Prevents `(r2, codex, windows)` patches from borrowing `(r1, claude, linux)` nomination exemption. |
| 7. Fail closed at limits and on the unknown | fixed here | Redacted task patches outside nominated `(repo_id, harness_id, os_name)` drop silently without minting slices. |
| 8. What actually left, and to whom | fixed here | Zero redacted cross-slice skill IDs leak into `skill_slices` or serialized JSON. |
| 9. The world outside the daemon | holds | Cross-OS / cross-harness host patches cannot spoof unnominated slice usage. |
| 10. Evidence and oracles | fixed here | Tested repo, harness, and OS mismatch axes in both delivery orders plus exact-slice positive twin (`M8` killed in `2.71s`). |
| 11. The document agrees with itself | holds | Matches Stream A redaction privacy rules and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.2 Lens #4 & #8. |

---

### `AB-R19-P2-1`: `DISCOVER` Deliveries Polluted `non_rand_rows` While Evaluator Accepted Invalid `DISCOVER` Evidence

#### 1. Invariant
`OUT_OF_SCOPE_DISCOVER` rows stay completely segregated from `WORK` assignment buckets (`non_rand_rows`), permit delivery strictly on `ACTIVE` `CandidateKind.HANDOFF`, and forbid non-`UNKNOWN` exposure when undelivered.

#### 2. Sibling Sweep
Audited [`classify_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py). Added `"discover_non_handoff_delivered"` and `"discover_undelivered_exposure"` in `classify_observation`, excluded `"discover"` rows from `non_rand_rows` in `evaluator.py`, and tested simulator `DISCOVER` (`HANDOFF` active + dormant + `LESSON`) round-tripped into `evaluate_holdout_batch` alongside 80 `WORK` tasks.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `DISCOVER` deliveries use separate `delivery_id`s without mutating `WORK` randomized state. |
| 2. Restore, rollback and migration rewind state | holds | Clean segregation across restored `LessonRef` epochs. |
| 3. Old binaries, old data, version fences | holds | Enforces `PrepareTaskMode.DISCOVER` & `CandidateKind.HANDOFF` contract cleanly. |
| 4. Every path to the same invariant | fixed here | Simulator and batch classifier agree identically on `DISCOVER` handoff vs lesson eligibility. |
| 5. Concurrency, shutdown and cutoffs | holds | `DISCOVER` beside `WORK` on the same `task_id` with distinct `delivery_id` stays `pipeline_violations == ()`. |
| 6. Authority, identity and scope | fixed here | Blocks delivered non-handoff or undelivered exposed `DISCOVER` observations. |
| 7. Fail closed at limits and on the unknown | fixed here | Emits explicit violations causing `"tương quan"` fallback instead of polluting cohorts. |
| 8. What actually left, and to whom | fixed here | Prevents spoofed exposure attribution on undelivered `DISCOVER` candidates. |
| 9. The world outside the daemon | not applicable | Pure domain classifier/evaluator. |
| 10. Evidence and oracles | fixed here | Tested clean `DISCOVER` alongside 80-task cohort, full simulator `DISCOVER` round-trip, and negative violations in [`round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #6. |

---

### `AB-R19-P2-2`: Multi-Delivery Normalization Order Sensitivity Within Tolerance

#### 1. Invariant
Multi-delivery normalization for a `(lesson_ref, task_id)` group must produce identical validity flags and canonical propensities regardless of raw input ordering.

#### 2. Sibling Sweep
Audited [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py), `audit_batch_delivery_consistency`, and `evaluator.py`. Sorted `rows` on full deterministic tie-break tuple `(delivery_id, delivery_sequence, assignment_probability, selection_probability, exposure, completeness, outcome, carryover_detected, repeat_error, user_correction)` and validated every raw row's `selection_probability` in `(0, 1]` and randomized `assignment_probability` in `(0, 1)` BEFORE dedup/normalization so `[1.0, 1.0 - 5e-13]` and `[0.0, 1e-13]` reject identically in every permutation.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Duplicate replay ordering does not alter validity verdicts or canonical row selection. |
| 2. Restore, rollback and migration rewind state | holds | Sort operates within `(lesson_ref, task_id)` using restore-safe 4-tuple `LessonRef`. |
| 3. Old binaries, old data, version fences | holds | Enforces uniform open-interval propensity bounds across all rows. |
| 4. Every path to the same invariant | fixed here | Pre-dedup raw validation guarantees first-seen bias cannot mask an out-of-range duplicate row. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Deterministic total sort eliminates list-arrival sensitivity across multi-delivery retries. |
| 6. Authority, identity and scope | holds | Prevents spoofing valid propensity on row 1 to smuggle boundary `1.0`/`0.0` rows. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects `[1.0, 1.0 - 5e-13]` and `[0.0, 1e-13]` in both permutations. |
| 8. What actually left, and to whom | holds | Propensity integrity protects unbiased IPW/ITT attribution. |
| 9. The world outside the daemon | not applicable | Pure domain normalizer. |
| 10. Evidence and oracles | fixed here | Verified both permutations for `[1.0, 1.0 - 5e-13]` and `[0.0, 1e-13]` in [`round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py). |
| 11. The document agrees with itself | fixed here | Documented in [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #5 & #7. |

---

### `AB-R19-P2-3`: Leakage Metrics Mixed Populations and Collapsed `1e-7` to `0.0000`

#### 1. Invariant
Holdout-arm leakage rate must divide solely by `HOLDOUT`-arm observations (`inactive_leakage_count` reported separately), and causal gate failure messages must format boundary rates without rounding small non-zero values to zero.

#### 2. Sibling Sweep
Audited [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (`SupplementaryExposureAnalysis`), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (`HoldoutExposureSummaryDto`), and [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py) (`format_probability_or_rate`). Added `inactive_leakage_count: int = 0` LAST on both domain and application exposure summaries, kept `holdout_leakage_rate` strictly over `holdout` rows, failed `causal_gates` when `holdout_leakage_count > 0 or inactive_leakage_count > 0`, and applied `format_probability_or_rate` (`1e-7` / `1-1e-7`) to gate failure strings (updating `round16.py` literal).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Read-only batch summary reporting. |
| 2. Restore, rollback and migration rewind state | holds | Applies identically per `LessonRef` cohort. |
| 3. Old binaries, old data, version fences | holds | Appends `inactive_leakage_count` cleanly with `0` default on exposure DTOs. |
| 4. Every path to the same invariant | fixed here | Domain `evaluator.py`, `_classify.py` formatter, and app `sp6_holdout_report.py` agree end-to-end. |
| 5. Concurrency, shutdown and cutoffs | holds | Preserves separate `holdout` vs `inactive` counters safely (`evaluator.py` `499 <= 500` lines). |
| 6. Authority, identity and scope | holds | Separates randomized holdout contamination from deactivated-lesson delivery leakage. |
| 7. Fail closed at limits and on the unknown | fixed here | Both `holdout_leakage_count > 0` and `inactive_leakage_count > 0` fail causal gates; `1e-7` formats non-zero (`1e-07`). |
| 8. What actually left, and to whom | fixed here | Simultaneous `holdout_leakage_count == 1` & `inactive_leakage_count == 1` leaves `holdout_leakage_rate == 1 / holdout_total`. |
| 9. The world outside the daemon | not applicable | Pure domain & DTO metrics calculation. |
| 10. Evidence and oracles | fixed here | Verified simultaneous leakage separation & `format_probability_or_rate(1e-7)` in [`round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #7 & #8 and Ledger §4.1. |

---

### `AB-R19-P2-4`: Integer Validation Gap, Hash Upper Bound, and Precision Assertions

#### 1. Invariant
Deterministic PRNG sampling must reject non-exact integer inputs (`type(...) is not int`), guarantee strict `< 1.0` floating-point mapping at maximum 53-bit digest output, and tests must verify exact values directly on domain, DTO, and JSON outputs.

#### 2. Sibling Sweep
Audited [`deterministic_unit_float`](../../src/superbrain/domain/measurement/holdout/simulator.py), `HoldoutSimulator.__init__`, `simulate_trial_observations`, `run_policy_stream`, and diagnostic precision formatting across `evaluator.py`, `sp6_holdout_report.py`, and `round16.py`. Enforced `type(x) is not int` on `seed` and `num_tasks`, switched to IEEE-754 53-bit `(digest >> 11) / 2**53` (`0.0 <= val < 1.0` even for `b"\xff" * 32`, preserving zero fixture diff across `option_comparison_multi_lesson_multi_delivery.json`), and checked independent literal diagnostics in `round16.py` & `round19_ab.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Deterministic seed hashing stays reproducible across retries/restarts. |
| 2. Restore, rollback and migration rewind state | holds | Existing holdout fixture counts remain byte-for-byte identical under 53-bit mapping. |
| 3. Old binaries, old data, version fences | holds | Strict `type(x) is not int` cleanly blocks `bool`/`float`/`str` coercion. |
| 4. Every path to the same invariant | fixed here | Applied strict integer guard across `HoldoutSimulator`, `simulate_trial_observations`, and `run_policy_stream`. |
| 5. Concurrency, shutdown and cutoffs | holds | `2**-53` unit interval guarantees strict half-open `[0.0, 1.0)` bounds for all 256-bit SHA digests. |
| 6. Authority, identity and scope | holds | Rejects booleans (`True`/`False`) disguised as `int` seeds or task counts. |
| 7. Fail closed at limits and on the unknown | fixed here | `1.5`, `"3"`, `None`, `True`, `False`, `0`, `-2` all raise `BrainError(ErrorCode.INVALID_INPUT)`. |
| 8. What actually left, and to whom | holds | Direct diagnostic & unrounded float assertions verified across domain dict, DTO dict, and canonical JSON. |
| 9. The world outside the daemon | not applicable | Pure domain PRNG/numeric validation. |
| 10. Evidence and oracles | fixed here | Patched `hashlib.sha256` with `0xff * 32` witness (`< 1.0`) and invalid `num_tasks` loop in [`round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #7 & #10. |

---

### `AB-R19-P2-5`: First-Call `DISCOVER` Context Binding Diverged Between Code and Fix Notes

#### 1. Invariant
Both `DISCOVER` and `WORK` first deliveries on a `task_id` must lock `_task_context` uniformly to the initial `(principal_id, repo_id, checkout_id)` tuple.

#### 2. Sibling Sweep
Audited [`HoldoutSimulator.assign_delivery`](../../src/superbrain/domain/measurement/holdout/simulator.py), `test_sp6_review_round16.py` (`L210-226`), and historical Round-16 note [`2026-12-06-sp6-round16-fix-notes.md`](2026-12-06-sp6-round16-fix-notes.md). Bound `self._task_context.setdefault(request.task_id, ctx)` on BOTH `DISCOVER` and `WORK` inside `HoldoutSimulator.assign_delivery` after `IDENTITY_MISMATCH` verification, and updated `test_sp6_review_round16.py` so conflicting subsequent `DISCOVER` and `WORK` requests after an initial `DISCOVER` fail `IDENTITY_MISMATCH` while matching context succeeds.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Failed `IDENTITY_MISMATCH` calls raise before storing context or advancing sequence counters. |
| 2. Restore, rollback and migration rewind state | holds | Consistent `(principal_id, repo_id, checkout_id)` task lock across modes. |
| 3. Old binaries, old data, version fences | holds | Enforces canonical `PrepareTaskMode` binding. |
| 4. Every path to the same invariant | fixed here | Initial `DISCOVER` now binds `_task_context` identically to initial `WORK`. |
| 5. Concurrency, shutdown and cutoffs | holds | Protects against interleaved `DISCOVER` -> `WORK` principal/checkout races on the same `task_id`. |
| 6. Authority, identity and scope | fixed here | Rejects `DISCOVER -> DISCOVER` and `DISCOVER -> WORK` mismatches across `principal_id`, `repo_id`, and `checkout_id`. |
| 7. Fail closed at limits and on the unknown | fixed here | Raises `BrainError(ErrorCode.IDENTITY_MISMATCH)` unconditionally on mismatch. |
| 8. What actually left, and to whom | holds | Prevents foreign principals/checkouts from reading `HANDOFF` items on an already-bound task. |
| 9. The world outside the daemon | not applicable | Pure in-memory simulator. |
| 10. Evidence and oracles | fixed here | Verified matching + mismatch axes for both `DISCOVER -> DISCOVER` and `DISCOVER -> WORK` in `test_sp6_review_round16.py`. |
| 11. The document agrees with itself | fixed here | Reconciled [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §5 Lens #6 with runtime & test suite. |

---

### `AB-R19-P2-6`: Ledger, Design Docs, and Fixtures Disagreed on Causal Gates, BH Scope, and Funnel Sources

#### 1. Invariant
All design docs, handover ledger prose, DTO docs, and JSON fixtures must describe identical BH family rules, zero-boundary CI behavior, leakage/SRM gates, parity scope, and Stream A funnel inputs.

#### 2. Sibling Sweep
Audited [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), and [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json). Fixed: (1) `jev_cost_approvals_durability.json` L5 `multi_user` description, (2) `sp6-metrics-report-oracle.md` `A-P5`/§8 clarifying upstream `QualityGateConfig` SRM provenance on `LessonBenefitInput`, (3) `sp6-holdout-design.md` `L58`/`L69` (`num_hypotheses_tested` finite `raw_p_value` family + `ci_95_low <= 0 <= ci_95_high` touching-zero neutral), and (4) `sp6-handover-ledger.md` §4.1 (`inactive_leakage_count == 0`), §5.1 `L244` (exact Stream D parity wording), `L245` (`straddles or touches 0`), and `L248` (all 5 Stream A funnel sources: `prepare_task`, `ServedReceipt`, `ArtifactReadAck`, `AgentSkillClaim`, `ObservedSkillUse`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Funnel receipt/ack distinction matches §3 Level 1–5 definitions verbatim. |
| 2. Restore, rollback and migration rewind state | holds | Preserves 4-tuple restore wording uniformly across A & B. |
| 3. Old binaries, old data, version fences | holds | Stream A `multi_user` pin parity matches fixture, oracle, and doc. |
| 4. Every path to the same invariant | holds | BH `num_hypotheses_tested` matches runtime code and Ledger note. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Cross-document & fixture parity remediation. |
| 6. Authority, identity and scope | holds | Clarifies Stream A takes upstream `QualityGateConfig` / holdout `failure_reasons` rather than recomputing raw SRM. |
| 7. Fail closed at limits and on the unknown | fixed here | CI touching zero (`ci_95_low <= 0 <= ci_95_high`) and `inactive_leakage_count == 0` documented consistently everywhere. |
| 8. What actually left, and to whom | holds | Funnel source enumeration in Ledger §5.1 accurately covers unverified claims vs server receipts/acks vs verified host observations. |
| 9. The world outside the daemon | holds | Local unattributed host files remain excluded from `observed`. |
| 10. Evidence and oracles | fixed here | Updated fixture and verified all 4 stream design doc blob SHAs cleanly against Commit 2 gates. |
| 11. The document agrees with itself | fixed here | Eliminated all 6 cited cross-document discrepancies across Ledger, Metrics design, Holdout design, and JSON fixture. |

---

### `AB-R19-P2-7`: Oracles and Mutation Receipts Needed Duplicate `case_id` Protection and Independent Single-Guard Proof

#### 1. Invariant
Every fixture-parity loop must detect duplicate `case_id` keys before dictionary lookup, and every single-guard remediation claim must be backed by an isolated mutation test and pinned document/fixture receipt.

#### 2. Sibling Sweep
Audited `round18.py`, `round19_ab.py`, `round19_cd.py`, `test_sp6_proposal_oracle.py`, and `sp6-handover-ledger.md`. Added pre-comprehension `len(case_ids) == len(set(case_ids))` assertions in `test_sp6_proposal_oracle.py` and `round18.py`, designed isolated self-contained test inputs in `round19_ab.py`/`round19_cd.py` so each mutation (`M1..M9`) fails deterministically without relying on upstream accidents, and captured full pre-fix RED (`037bdcb3:src`) plus all 9 single-guard mutation commands/outputs (`M1..M9`, including `M9` `extra[:512]`) alongside `git hash-object` doc blob SHAs.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Replay and crash durability guards isolated and mutation-tested. |
| 2. Restore, rollback and migration rewind state | holds | Cold-restore `epoch_regressed` guard isolated by `M2`. |
| 3. Old binaries, old data, version fences | holds | Doc blob SHAs explicitly pin every Markdown artifact read by parity suites. |
| 4. Every path to the same invariant | holds | Each of the 9 isolated mutations modifies strictly one guard condition in Commit 1 (`30a78e81`). |
| 5. Concurrency, shutdown and cutoffs | holds | Duplicate `case_id` assertions prevent silent dict-key overwrites across test fixtures. |
| 6. Authority, identity and scope | holds | `M1`, `M3`, `M4`, `M5`, `M8` directly witness authority/scope isolation guards. |
| 7. Fail closed at limits and on the unknown | holds | `M9` proves `_apply_strict` fails RED on `keys_514[-1]` when `extra` is capped to `[:512]`. |
| 8. What actually left, and to whom | holds | Receipt commands use portable `$TEMP/...` paths with zero repo edits. |
| 9. The world outside the daemon | holds | All mutation harnesses run strictly against `git archive` copies under `$TEMP`. |
| 10. Evidence and oracles | fixed here | Observed `9/9` Round-19 tests RED on `037bdcb3:src` and `9/9` isolated mutations RED (`M1..M9`). |
| 11. The document agrees with itself | fixed here | Synced verbatim commands, exit codes, durations, failing lines, and doc SHAs to Ledger §6. |

---

## Oracle Update Ledger

- **`test_sp6_review_round7.py` untouched:** Diff vs `e4948baa` / `037bdcb3` is zero.
- **New Round-19 regression suites:** [`tests/domain/test_sp6_review_round19_ab.py`](../../tests/domain/test_sp6_review_round19_ab.py) (`251` lines, `4` tests) and [`tests/domain/test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py) (`387` lines, `5` tests).
- **Strengthened / contract-aligned existing suites:** Updated [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py) (added duplicate-free `case_id` & exact per-case `open_decisions` set assertions), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py) + `remediations`/`round2/3/4` (`on_intent_committed` / `emit_fn` hook parity), [`test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py) (`issue_recovery_grant` scoped grant parity), [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py) & [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) (lawful deactivation `delivery_sequence`, `DISCOVER` first-call `_task_context`, `1e-7` literal rate formatting), and [`test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py) (unique `case_id` check).
- **Fixture & design docs aligned:** Updated [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md).

---

## Verification & Mutation Receipts (`CODE_SHA = 30a78e81cb9f014c324e0393737969bed4feaf74`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Pinned Design Document Blob SHAs (`git hash-object` at Commit 2):**
  - `docs/design/sp6-metrics-report-oracle.md`: `8a57c4376874c6d5f41fd8cec3543eae57a5f5fe` (`833` lines)
  - `docs/design/sp6-holdout-design.md`: `7629aea9876f62b60d75616de5c2ab5684b14091` (`118` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `41b434bf3cbd4bd980b26941a1b81a303d063808` (`182` lines)
  - `docs/design/sp6-change-proposal-oracle.md`: `f09fab42b444ff903de61911209301de86722475` (`111` lines)
- **Pre-fix RED (`git archive 037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4:src` into `$TEMP/sp6_r19_mut_work/red/src`, zero repo edits):**
  - `PYTHONPATH=$TEMP/sp6_r19_mut_work/red/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_ab.py tests/domain/test_sp6_review_round19_cd.py` -> **exit=1, `2.97s` (`9 failed in 0.87s`)** (all 4 Round-19 AB tests and all 5 Round-19 CD tests failed RED).
- **9 Isolated Single-Guard Mutations (`30a78e81cb9f014c324e0393737969bed4feaf74:src` copied to `$TEMP/sp6_r19_mut_work/<name>/src`, zero repo edits):**
  1. `M1` (`exporter.py:447` `{r.public_id for r in expected_revs}` -> `policy.revoked_public_ids`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M1_stream_c_computed_vs_direct_revocation/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_cd.py -k direct_vs_derived` -> **exit=1, `2.70s` (`1 failed, 4 deselected in 0.54s`; `REVOCATION_LIST_STALE is not SKILL_REVOKED`)**.
  2. `M2` (`revocation.py:478` `epoch_regressed = False`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M2_stream_c_epoch_regressed_marker_latch/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_cd.py -k test_cd_r19_p1_1` -> **exit=1, `2.61s` (`1 failed, 4 deselected in 0.54s`; `DID NOT RAISE BrainError` at L102)**.
  3. `M3` (`_reconcile.py:138` unmapped unrevoked `else: pass`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M3_stream_c_unmapped_skill_fail_closed/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_cd.py -k test_cd_r19_p1_2` -> **exit=1, `3.52s` (`1 failed, 4 deselected in 0.73s`; `DID NOT RAISE BrainError` at L188)**.
  4. `M4` (`exporter.py:475` `if False:` skipping `on_intent_committed` guard): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M4_stream_c_on_intent_committed_required/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_cd.py -k test_cd_r19_p1_3` -> **exit=1, `3.48s` (`1 failed, 4 deselected in 0.57s`; `DID NOT RAISE BrainError` at L235)**.
  5. `M5` (`oracle.py:326` restoring `and grant_trust_generation is None` bypass): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M5_stream_d_apply_grant_authority_bypass/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_cd.py -k test_cd_r19_p1_4` -> **exit=1, `3.86s` (`1 failed, 4 deselected in 0.72s`; `None != 'apply_approval_or_grant_required'` at L284)**.
  6. `M6` (`simulator.py:176` skipping `_task_inactive_refs.add(...)`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M6_stream_b_sticky_inactive_reactivation/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_ab.py -k test_ab_r19_p1_1` -> **exit=1, `2.77s` (`1 failed, 3 deselected in 0.35s`; `SHOW is not INELIGIBLE_INACTIVE` at L64)**.
  7. `M7` (`_classify.py:210` `if False:` skipping `task_complete_outcomes` check): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M7_stream_b_cross_lesson_complete_outcome/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_ab.py -k test_ab_r19_p1_2` -> **exit=1, `3.31s` (`1 failed, 3 deselected in 0.41s`; `'conflicting_task_outcomes' not in ()` at L113)**.
  8. `M8` (`calculator.py:339` collapsing `valid_nom_task_refs` check to `(task_id, pk)`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M8_stream_a_patch_redaction_slice_scope/src uv run --locked pytest -q tests/domain/test_sp6_review_round19_ab.py -k test_ab_r19_p1_3` -> **exit=1, `2.71s` (`1 failed, 3 deselected in 0.49s`; `('r2', 'claude', 'linux')` leaked into `skill_slices` at L150)**.
  9. `M9` (`_sp6_bundle_privacy.py:188` `for mk, mv in extra[:512]:`): `PYTHONPATH=$TEMP/sp6_r19_mut_work/M9_stream_c_apply_strict_extra_slice_512/src uv run --locked pytest -q tests/domain/test_sp6_review_round11.py` -> **exit=1, `14.55s` (`1 failed, 3 passed in 12.22s`; `DID NOT RAISE PublicBundleError` on `keys_514[-1]` at L308)**.
- **Post-Commit-1 `30a78e81cb9f014c324e0393737969bed4feaf74` 4-Gate Check (`OVER500=[]`, `INIT_ABSENT=True`, `FORBIDDEN_DIFF=''`):**
  - `uv run --locked ruff check --no-cache src tests scripts`: `rc=0`, `0.34s` (`All checks passed!`)
  - `uv run --locked lint-imports --no-cache`: `rc=0`, `0.47s` (`Contracts: 2 kept, 0 broken`; `Analyzed 211 files, 1327 dependencies`)
  - `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r19_c1_mypy src tests`: `rc=0`, `11.31s` (`Success: no issues found in 472 source files`)
  - `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r19_c1_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py tests/domain/test_sp6_review_round16.py tests/domain/test_sp6_review_round18.py tests/domain/test_sp6_review_round19_ab.py tests/domain/test_sp6_review_round19_cd.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py`: `rc=0`, `16.11s` wrapper (**`103 passed, 11 warnings in 15.06s`**; `0` SP6 warnings).
- **Post-Commit-2 Re-Gate:** Re-verified on clean Commit 2 docs (`git diff 30a78e81..HEAD -- src/ tests/` empty; outputs saved alongside Commit-2 SHA verification).
