# SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope)

**Date:** 2026-12-06 · **Baseline:** `33f017f` · **Scope:** **`fixture`** (`SP4_PROMOTION_SCOPE = "fixture"`)

## 1. Explicit Scope Notice (`fixture` vs `native`)

- **Scope:** Strictly **`fixture`** only (`tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py`).
- SP3 skill storage tables (`SkillVersion`, `SkillPin`, `SkillUsage`, `ReadAck`, `SkillRef` with `revision_epoch`) and SP4-4 production `application/skill_promotion.py` do not exist yet on baseline `33f017f`.
- **Requirement sources in this checkout:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`, `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`, and `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md` (note: the SP4 implementation plan file is external to this `33f017f` checkout).
- **Reusability:** `PromotionBackendProtocol`, `SkillRef`, `CanonicalPromotionManifest`, `build_batch_promotion_manifest`, `build_promotion_approval_message`, `build_repo_xy_batch_dataset`, `assert_promotion_state_unchanged`, and `assert_batch_promotion_transition` are isolated from storage internals so the same oracle tests can execute against real SP3+SP4 transaction APIs once SP3 lands. Note that `capture_state(repo_principals=...)` probes `read_evidence` directly through the backend contract instead of deriving ACL booleans from internal dictionaries.
- **Native production check already exercised:** `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` exercises the real `superbrain.core.proposals.assert_not_skill_or_internal_target` and `superbrain.application.review_apply.ReviewApplyService.create_proposal` against real SQLite/policy storage (`trusted_tmp`), including a non-skill positive twin (`CLAUDE.md`).

## 2. Repo X / Repo Y 2-Skill Batch Dataset

All identities below are synthetic fixture identities under `store_id = "store-sp4-4-fixture"`, `owner_id = "owner-dan"` (with `other_owner_id = "owner-mallory"` for cross-owner isolation):

| Entity / ID | Owner | Repo / Scope | Group / Variant | Full `SkillRef` / Digest | Role in Dataset |
|---|---|---|---|---|---|
| `skill-alpha` v1 | `owner-dan` | `repo-x` / `project` | `grp-alpha` / `var-alpha-main` | `(skill-alpha, epoch=1, rev=1, <closure>)` | Pinned in `repo-x` via `SkillPin` (`alpha_v1`); patched to v2 without `adopt`. |
| `skill-alpha` v2 | `owner-dan` | `repo-x` / `project` | `grp-alpha` / `var-alpha-main` | `(skill-alpha, epoch=1, rev=2, <closure>)` | Batch item 1 (`reuse_read_ack_count=4`, ranked #1 in promotion queue). |
| `skill-beta` v1 | `owner-dan` | `repo-x` / `project` | `grp-beta` / `var-beta-main` | `(skill-beta, epoch=1, rev=1, <closure>)` | Batch item 2 (`reuse_read_ack_count=2`, 3-file closure: `SKILL.md`, `checklist.md`, `examples.md`). |
| `skill-gamma` v1 | `owner-dan` | `repo-x` / `project` | `grp-gamma` / `var-gamma-main` | `(skill-gamma, epoch=1, rev=1, <closure>)` | Control project skill (`reuse_read_ack_count=0`), excluded from batch; stays `project`. |
| `ev-alpha-1`, `ev-alpha-2`, `ev-beta-1`, `ev-gamma-1` | `owner-dan` | `repo-x` only | — | SHA-256 of synthetic evidence bytes | Private source evidence linked via `LineageRef`; never crosses repo ACL. |

## 3. Before / After State Tables (2-Skill Batch Positive Case)

Tested by `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` and asserted via `assert_batch_promotion_transition`:

| State Dimension | Before Approval (`project`) | After Atomic Batch Promotion (`owner`) |
|---|---|---|
| `skill-alpha` v2 `scope` & `SkillRef` | `project`, `(skill-alpha, 1, 2, D_alpha2)`, `promoted=False` | `owner`, **exact same** `(skill-alpha, 1, 2, D_alpha2)`, `promoted=True` |
| `skill-beta` v1 `scope` & `SkillRef` | `project`, `(skill-beta, 1, 1, D_beta1)`, `promoted=False` | `owner`, **exact same** `(skill-beta, 1, 1, D_beta1)`, `promoted=True` |
| `skill-gamma` v1 `scope` (unpromoted) | `project`, `promoted=False` | `project`, `promoted=False` (unchanged) |
| Resource closure (`closure_resource_digests`) | Sorted canonical `ResourceDigest` tuple | Identical `closure_resource_digests` and `lineage` |
| `owner_head[(owner-dan, grp-alpha, var-alpha-main)]` | Absent (`None`) | `(skill-alpha, 1, 2, D_alpha2)` |
| `owner_head[(owner-dan, grp-beta, var-beta-main)]` | Absent (`None`) | `(skill-beta, 1, 1, D_beta1)` |
| `repo-x` `SkillPin[(owner-dan, repo-x, grp-alpha)]` | `(skill-alpha, 1, 1, D_alpha1)` | **Unchanged** `(skill-alpha, 1, 1, D_alpha1)` (`prepare_task` for X keeps serving v1) |
| `repo-y` visibility (`prepare_task`, `search_knowledge`, `get_artifact`) | Denied (`[]` / `NOT_FOUND` on all X skills) | Reads `alpha_v2` & `beta_v1` with `scope="owner"`, `promoted=True`; `gamma_v1` still `NOT_FOUND` |
| `owner-mallory` (`repo-other`) visibility | Denied (`NOT_FOUND`) | Denied (`NOT_FOUND`) |
| Source evidence ACL (`ev-alpha-1/2`, `ev-beta-1`) | `repo-x`: `allowed`; `repo-y`: `not_found` | `repo-x`: `allowed`; `repo-y`: **`not_found`** (verified both via `capture_state` and direct post-commit `read_evidence` calls) |

## 4. Canonical Batch Promotion Manifest: `spec_locked` vs `pending_§19`

Defined in `MANIFEST_FIELD_TAGS` in `tests/support/sp4_promotion_fixtures.py`:

| Field | Classification | Specification / Decision Basis |
|---|---|---|
| `store_id` | `spec_locked` | §11.3 `ApprovalMessage.store_id` |
| `owner_id` | `spec_locked` | §8.7 & §11.3 `ApprovalMessage.owner_id` |
| `target_scope` | `spec_locked` | §8.7 promotion target scope (`"owner"`) |
| `items[].skill_ref` | `spec_locked` | §8.7 & §8.8 full 4-tuple `(skill_id, revision_epoch, revision, digest)` |
| `items[].group_id`, `items[].variant_id` | `spec_locked` | §8.8 head scope key `(group, variant, scope, repo)` |
| `items[].closure_resource_digests` | `spec_locked` | §11.3 full digest closure of all accompanying resources |
| `envelope.action` | `spec_locked` | §11.3 `ApprovalAction.SKILL_PROMOTE` (also reused with distinct `canonical_digest` subjects for default switch / merge until dedicated sub-actions lock in §19) |
| `envelope.risk_level` | `spec_locked` | §11.3 server-classified risk (`low` for plain-text skills) |
| `envelope.trust_generation`, `nonce`, `expires_at` | `spec_locked` | §11.3 `ApprovalMessage` replay/expiry/trust binding |
| `schema_version` (`1`) | **`pending_§19`** | SP4-0 note §3 #5 proposed canonical manifest version |
| `source_repo_id` | **`pending_§19`** | SP4-0 note §3 #5 proposed single-origin repo binding per batch |
| `items` canonical sort order | **`pending_§19`** | Deterministic sort by `SkillRef.sort_key()` (item tuple itself is `spec_locked`) |
| `items[].expected_owner_head_ref` | **`pending_§19`** | SP4-0 note §3 #5 proposed optimistic concurrency precondition on owner head |

## 5. Atomic Whole-Batch Refusal Matrix

Every case signs a valid batch approval for 2 skills (`skill-alpha` v2 + `skill-beta` v1), mutates **one** condition, invokes `commit_batch_promotion`, asserts BOTH the exact `ErrorCode` AND exact reason substring, and asserts `assert_promotion_state_unchanged(before, after)`:

| Case / Mutation | Test Function | Asserted `(ErrorCode, reason)` | Verified Outcome |
|---|---|---|---|
| `revision_epoch` changed on item 2 after restore (`epoch 1 -> 2`, same revision & digest; item 1 survives at `epoch=1`) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "skill_ref_missing_or_epoch_changed:skill-beta")` | Item 2 refused; both stay `project`; fresh approval with `(alpha@e1, beta@e2)` succeeds (positive twin) |
| Resource bytes/digest mutated on item 2 (`examples.md` tampered) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "resource_closure_changed:skill-beta")` | Both items stay `project`; no partial commit |
| Source head revision advanced (`beta_v1 -> beta_v2`) | `test_atomic_whole_batch_refusal_matrix[head_revision_source_advanced]` | `(REVISION_CONFLICT, "source_head_revision_changed:skill-beta")` | Refused; no state change |
| Target `owner_head` changed after signing (`expected_owner_head_ref` mismatch) | `test_atomic_whole_batch_refusal_matrix[owner_head_expected_conflict]` | `(REVISION_CONFLICT, "owner_head_mismatch:skill-beta")` | Refused; no state change |
| Signer revoked (without bumping `trust_generation`) | `test_atomic_whole_batch_refusal_matrix[signer_revoked]` | `(UNAUTHENTICATED, "signer_revoked")` | Refused; no state change |
| `trust_generation` bumped (signer still active) | `test_atomic_whole_batch_refusal_matrix[trust_generation_bumped]` | `(REVISION_CONFLICT, "trust_generation_mismatch")` | Refused; no state change |
| Signature tampered | `test_atomic_whole_batch_refusal_matrix[signature_tampered]` | `(UNAUTHENTICATED, "invalid_approval_signature")` | Refused; no state change |
| Approval expired (`now > expires_at`) | `test_atomic_whole_batch_refusal_matrix[approval_expired]` | `(REVISION_CONFLICT, "approval_expired")` | Refused; no state change |
| Nonce replayed | `test_atomic_whole_batch_refusal_matrix[nonce_replayed]` | `(REVISION_CONFLICT, "nonce_already_consumed")` | Refused; no state change |
| Wrong approval action (`SKILL_ACTIVATE` instead of `SKILL_PROMOTE`) | `test_atomic_whole_batch_refusal_matrix[wrong_action]` | `(REVISION_CONFLICT, "approval_action_mismatch")` | Refused; no state change |
| Repo policy `manual_submission_enabled=False` | `test_atomic_whole_batch_refusal_matrix[policy_disabled]` | `(POLICY_UNAVAILABLE, "repo_policy_disabled")` | Refused; no state change |
| Policy store locked after restore (`policy_locked=True`) | `test_atomic_whole_batch_refusal_matrix[policy_locked]` | `(POLICY_UNAVAILABLE, "policy_locked")` | Refused; no state change |
| `project-content` fail: repo identifier (`repo-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_repo_name]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:forbidden_identifier:repo-x")` | Refused; no state change |
| `project-content` fail: absolute path (`D:\...`) | `test_atomic_whole_batch_refusal_matrix[project_content_abs_path]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:absolute_path")` | Refused; no state change |
| `project-content` fail: secret / `<private>` via `PrivacyFilter` | `test_atomic_whole_batch_refusal_matrix[project_content_secret]` | `(INVALID_INPUT, "project_content_rejected:privacy_filter_redacted")` | Refused; no state change |
| Resource digest quarantined in batch | `test_atomic_whole_batch_refusal_matrix[resource_quarantined]` | `(QUARANTINED, "resource_quarantined:skill-beta")` | Refused; no state change (plus `test_quarantine_blocks_across_all_scopes_and_pins` across all read paths) |
| Lineage evidence revoked (`ev-beta-1`) | `test_atomic_whole_batch_refusal_matrix[lineage_restricted]` | `(QUARANTINED, "lineage_restricted:skill-beta")` | Refused; no state change |
| Wrong `target_scope` (`PUBLIC` instead of `OWNER`) | `test_atomic_whole_batch_refusal_matrix[wrong_target_scope]` | `(INVALID_INPUT, "invalid_target_scope")` | Refused; no state change |
| Wrong `source_repo_id` (`repo-y` for `repo-x` skills) | `test_atomic_whole_batch_refusal_matrix[wrong_source_repo]` | `(INVALID_INPUT, "source_repo_mismatch:skill-alpha")` | Refused; no state change |
| Mixed-repo batch (`alpha` from `repo-x`, `y_rec` from `repo-y`) | `test_atomic_whole_batch_refusal_matrix[mixed_repo_batch]` | `(INVALID_INPUT, "source_repo_mismatch:skill-y-only")` | Refused; no state change |
| Cross-owner item (`owner-mallory` item claiming `source_repo_id=repo-x`) | `test_atomic_whole_batch_refusal_matrix[wrong_owner_item]` | `(NOT_FOUND, "wrong_owner:skill-alien")` | Refused; no state change |
| Non-active revision (`status=PENDING_APPROVAL`) | `test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]` | `(REVISION_CONFLICT, "skill_not_active:skill-script")` | Refused; no state change |
| Unactivated scripted resource (`status=ACTIVE` with `executable=True`) | `test_atomic_whole_batch_refusal_matrix[scripted_resource_unactivated]` | `(INVALID_INPUT, "unactivated_scripted_resource:skill-exec")` | Refused; no state change |
| Unsupported manifest `schema_version=99` | `test_atomic_whole_batch_refusal_matrix[unsupported_schema_version]` | `(UNSUPPORTED_VERSION, "unsupported_manifest_schema_version")` | Refused; no state change |

## 6. Variant Merge, Q25 Harness Skill Dir Ban, and Parameterized §19 Thresholds

- **Variant Merge (`test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion` & `test_approve_variant_merge_refuses_stale_quarantined_or_unsigned`):**
  - Merge proposal contains unified diffs against **both** `var-a` (`diff_vs_a`) and `var-b` (`diff_vs_b`), binds full source refs + `merged_ref_digest` + `closure_resource_digests`, and sets `merged_lineage == var_a.lineage | var_b.lineage` (including `provider_egress=False` taint from `repo-y`, §20 case 97).
  - Before approval, both variants, both `SkillPin`s, and `owner_default` remain untouched; batch promotion rejects merge candidates.
  - `approve_variant_merge` requires signed `ApprovalMessage` via `build_variant_merge_approval_message` and rechecks live source heads, merged bytes integrity, quarantine/lineage, project-content, and single-use pending status (`second_approve` refused; 6 refusal cases tested).
- **Q25 Harness Skill Directory Pre-Approval Ban (`test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`):**
  - Positive twin (`checkout / "CLAUDE.md"`) succeeds (`1` pending proposal), while real `assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal` reject checkout-relative and home-relative paths under `.claude/skills`, `.codex/skills`, `.agents/skills`, `.gemini/skills`, `.gemini/antigravity/skills`, and `.gemini/config/skills` with `ErrorCode.UNSAFE_PATH` and `0` files on disk.
- **Parameterized `default` Evidence Boundaries (`pending_§19` defaults: `min_read_acks=5`, `min_distinct_repos=2` / `min_distinct_tasks_single_repo=3`, `require_non_inferior_success_rate=True`):**
  - Parameterized over `threshold_n in [5, 3]` and `offset in [-1, 0, 1]`.
  - Counts **only** deduplicated `mcp_delivery` events matching exact full `SkillRef` (including `revision_epoch`) with valid `ServedReceipt` + `ReadAck`.
  - `DefaultSwitchProposal.proposal_digest()` and `build_default_switch_approval_message` bind full `candidate_ref`, `current_default_ref`, `candidate_closure_digests`, and exact counts.
  - `apply_default_switch` rechecks live `owner_defaults`, `current_default_ref`, `candidate_ref`, quarantine/lineage, `policy_locked`, signer/nonce/expiry, and live thresholds (`test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`: 9 refusal cases, pin stays exact on all).
- **Parameterized `dormant` Idle Boundaries (`pending_§19` default: `idle_days=90`):**
  - Parameterized over `idle_days_threshold in [90, 30]` and `offset in [-1, 0, 1]`.
  - `local_file` usage never resets the idle timer; `ServedReceipt`/`ReadAck` refreshes `variant_activity`.
  - At `d - 1` days, variant stays `active`; at `d` and `d + 1` days, variant transitions to `dormant`, while `repo-x`'s `SkillPin` stays pinned to that exact `SkillRef` (`pinned_variant_dormant`, never shifted to active `owner_default`).
  - Owner restore (`restore_dormant_variant`) requires owner CLI authority and leaves all `SkillPin`s and `owner_defaults` untouched.

## 7. TDD RED, Gates & Behavioral Mutation Receipts

- **Initial RED (stubbed `FixturePromotionStore` baseline):** `37 failed, 2 passed` on `tests/integration/test_sp4_skill_promotion.py` (`NotImplementedError("stub baseline")`).
- **GREEN & Architecture Gates (Python 3.14.3 & Python 3.11.9):**
  - `uv sync --frozen --offline`: synced cleanly.
  - `.venv\Scripts\ruff.exe check src tests scripts`: `All checks passed!`
  - `.venv\Scripts\mypy.exe src tests scripts`: `Success: no issues found in 569 source files`
  - `.venv\Scripts\lint-imports.exe`: `Analyzed 276 files, 1874 dependencies. Contracts: 2 kept, 0 broken.`
  - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py` (Python 3.14.3): `67 passed`.
  - Isolated Python 3.11.9 (`venv311` with `PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `67 passed`.
- **Isolated Behavioral Mutations (12/12 killed at target assertions in temp copy):**
  1. `partial_commit_on_epoch_fail` -> KILLED (`AssertionError: skills table changed unexpectedly`).
  2. `leak_repo_x_evidence_to_repo_y` -> KILLED (`Failed: DID NOT RAISE BrainError`).
  3. `leak_repo_x_evidence_after_promotion` -> KILLED inside `assert_batch_promotion_transition` via `capture_state` probing `read_evidence`.
  4. `shift_repo_pin_on_default_change` -> KILLED (`test_default_switch_threshold_boundary_read_ack_only`).
  5. `count_served_only_as_read_ack` -> KILLED (`test_default_switch_threshold_boundary_read_ack_only`).
  6. `drop_project_content_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[project_content_*]`).
  7. `shift_pin_when_variant_goes_dormant` -> KILLED (`test_dormant_idle_threshold_and_restore_without_shifting_pins`).
  8. `drop_signer_revoked_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[signer_revoked]`).
  9. `drop_wrong_owner_item_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[wrong_owner_item]`).
  10. `drop_status_active_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]`).
  11. `drop_default_changed_guard_on_default_switch` -> KILLED (`test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[default_changed]`).
  12. `drop_source_head_guard_on_merge_approve` -> KILLED (`test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[source_variant_advanced]`).

## 8. Review Remediation Fix Notes (3-Part Notes) & 11-Lens Check

### Fix Note — F1 (Lens 2 + Lens 10: Preserve commit-time `revision_epoch` on surviving items)
1. **Invariant:** A committed skill revision retains the `revision_epoch` in which it was committed; refusal must come from the target ref no longer existing or no longer matching the manifest/head, never from comparing every item's epoch against the store's current `restore_epoch`.
2. **Sibling sweep:** Checked `_validate_promotion_item` (fixed here: removed `rec.ref.revision_epoch != self.restore_epoch`), `prepare_task` / `search_knowledge` / `get_artifact` (look up by exact `SkillRef` without filtering against `self.restore_epoch` — holds), `_valid_read_ack_events` (matches exact 4-tuple `SkillRef`, tested cross-epoch isolation — holds), `approve_variant_merge` (uses source `SkillRef`s across epochs while minting merged ref at current `self.restore_epoch` — holds), and `apply_default_switch` (pins exact `candidate_ref` & `current_default_ref` — holds).
3. **Lens table (F1 + new positive twin surface):**
   - 1. Crash between two durable steps: `holds` (validation precedes all mutations in `commit_batch_promotion`; full DB crash points belong to SP3+SP4 runtime).
   - 2. Restore, rollback and migration rewind state: `fixed here` (surviving epoch-1 `alpha_v2` promotes alongside epoch-2 `beta_replayed` on fresh approval, while stale epoch-1 approval targeting replaced item 2 refuses naming `skill-beta`; cross-epoch `ReadAck` rejected).
   - 3. Old binaries, old data, version fences: `holds` (`schema_version` fence enforced).
   - 4. Every path to the same invariant: `holds` (`commit_batch_promotion`, `get_artifact`, `prepare_task`, `evaluate_default_switch`, `apply_default_switch`).
   - 5. Concurrency, shutdown and cutoffs: `not applicable` (single-threaded in-memory fixture store).
   - 6. Authority, identity and scope: `holds` (fresh approval over exact `(alpha@e1, beta@e2)` required after restore).
   - 7. Fail closed at limits and on the unknown: `holds` (missing/replaced `SkillRef` fails closed with `REVISION_CONFLICT`).
   - 8. What actually left, and to whom: `holds` (post-restore promotion keeps `repo-x` evidence private).
   - 9. The world outside the daemon: `not applicable` (in-memory store epoch).
   - 10. Evidence and oracles: `fixed here` (positive twin added for surviving epoch-1 item + refusal asserts `skill-beta` reason).
   - 11. The document agrees with itself: `fixed here` (§5 and §7 updated to match).

### Fix Note — F2 (Lens 10 + Lens 11: Unshadowed refusal guards & exact `(code, reason)` oracle assertions)
1. **Invariant:** Every negative case in a refusal matrix must fail solely at its own guard and assert the exact expected error code and reason so dropping any single guard kills its corresponding test row.
2. **Sibling sweep:** Checked `revoke_signer` (fixed here: removed silent `trust_generation` bump to match `src/superbrain/storage/_policy_approvals.py`, and split `trust_generation_bumped`), `wrong_owner_item` (fixed here: set `source_repo_id=refs.repo_x` so only `owner_id` guard fires), `pending_approval_scripted_item` vs `scripted_resource_unactivated` (fixed here: separated `skill_not_active` from `unactivated_scripted_resource`), and all 22 rows of `test_atomic_whole_batch_refusal_matrix` plus F3/F4 refusal matrices (all assert exact `(ErrorCode, reason)`).
3. **Lens table (F2):**
   - 1. Crash between two durable steps: `holds` (all refusal rows assert `assert_promotion_state_unchanged`).
   - 2. Restore, rollback and migration rewind state: `holds` (`trust_generation_bumped` and `policy_locked` verified distinctly).
   - 3. Old binaries, old data, version fences: `holds` (`unsupported_schema_version` asserts `UNSUPPORTED_VERSION`).
   - 4. Every path to the same invariant: `holds` (`_verify_signed_approval` shared by batch promotion, variant merge approval, and default switch).
   - 5. Concurrency, shutdown and cutoffs: `not applicable` (single-threaded in-memory fixture).
   - 6. Authority, identity and scope: `fixed here` (`signer_revoked`, `wrong_owner_item`, `signature_tampered`, `wrong_action` verified without shadowing).
   - 7. Fail closed at limits and on the unknown: `holds` (every error path asserts exact code and reason).
   - 8. What actually left, and to whom: `holds` (`project_content_*` and `lineage_restricted` verified distinctly).
   - 9. The world outside the daemon: `not applicable` (in-memory fixture).
   - 10. Evidence and oracles: `fixed here` (per-guard mutations `drop_signer_revoked_guard`, `drop_wrong_owner_item_guard`, `drop_status_active_guard` killed at exact assertions).
   - 11. The document agrees with itself: `fixed here` (§5 table lists exact `(ErrorCode, reason)` matching code).

### Fix Note — F3 (Lens 6: Full-identifier approval & live precondition recheck for `apply_default_switch`)
1. **Invariant:** An owner-default change approval must bind the full immutable identifiers of both candidate and current default along with exact counts and closure digests, and all preconditions must be re-read live at apply time before mutating state.
2. **Sibling sweep:** Checked `DefaultSwitchProposal.proposal_digest()` & `build_default_switch_approval_message` (fixed here: added full `candidate_ref`, `current_default_ref`, `candidate_closure_digests`, integer counts, `threshold_config`), `apply_default_switch` (fixed here: re-reads `policy_locked`, `owner_defaults`, `current_default_ref`, `candidate_ref`, closure/bytes integrity, quarantine/lineage, `project-content`, and live `evaluate_default_switch`), `commit_batch_promotion` (already binds full `SkillRef` + closures + live recheck — holds), and `approve_variant_merge` (updated under F4).
3. **Lens table (F3 + new `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`):**
   - 1. Crash between two durable steps: `holds` (live validations precede `consumed_nonces` and `owner_defaults` mutation).
   - 2. Restore, rollback and migration rewind state: `fixed here` (`candidate_epoch_changed_same_digest` and `policy_locked` refused cleanly).
   - 3. Old binaries, old data, version fences: `holds` (`threshold_config` serialized in canonical digest).
   - 4. Every path to the same invariant: `holds` (`evaluate_default_switch` and `apply_default_switch` both enforce quarantine, active owner scope, and thresholds).
   - 5. Concurrency, shutdown and cutoffs: `not applicable` (single-threaded fixture; stale `default_changed` / `candidate_head_advanced` tested).
   - 6. Authority, identity and scope: `fixed here` (full `SkillRef`s and closure bound in Ed25519-signed `ApprovalMessage`; `signer_revoked`, `nonce_replayed`, `approval_expired` refused; note action reuse tagged `pending_§19`).
   - 7. Fail closed at limits and on the unknown: `holds` (`threshold_no_longer_met` fails closed).
   - 8. What actually left, and to whom: `holds` (`check_project_content` rechecked at apply time).
   - 9. The world outside the daemon: `holds` (existing `repo-x` `SkillPin` untouched on every refusal and success).
   - 10. Evidence and oracles: `fixed here` (9 negative cases + `drop_default_changed_guard_on_default_switch` mutant killed).
   - 11. The document agrees with itself: `fixed here` (§4 and §6 updated).

### Fix Note — F4 (Lens 6 + §8.7: Signed approval & live recheck for `approve_variant_merge`)
1. **Invariant:** No merged skill revision may enter `owner` scope without a valid signed approval binding its exact merged digest, resource closure, lineage union, and full source variant refs, rechecked against live store state at commit time.
2. **Sibling sweep:** Checked `propose_variant_merge` (binds `new_skill_id`, `new_variant_id`, `merged_ref_digest`, `closure_resource_digests`, rejects scripted resources and project content), `build_variant_merge_approval_message` & `approve_variant_merge` (fixed here: requires signed `ApprovalMessage`, checks `policy_locked`, `pending_review` status, signature/nonce/expiry/signer, live `owner_heads` for both source variants, quarantine/lineage, merged bytes integrity, lineage union, and project-content), `commit_batch_promotion` (holds), and `apply_default_switch` (fixed under F3).
3. **Lens table (F4 + new `test_approve_variant_merge_refuses_stale_quarantined_or_unsigned`):**
   - 1. Crash between two durable steps: `holds` (all checks precede `merge_proposals` status update and `add_skill`).
   - 2. Restore, rollback and migration rewind state: `holds` (`merged_ref` committed with `revision_epoch=self.restore_epoch`; `trust_generation` and `policy_locked` enforced).
   - 3. Old binaries, old data, version fences: `holds` (canonical `skill_variant_merge` digest envelope).
   - 4. Every path to the same invariant: `holds` (cannot bypass merge queue via `commit_batch_promotion` or unapproved `approve_variant_merge`).
   - 5. Concurrency, shutdown and cutoffs: `not applicable` (single-threaded fixture; `source_variant_advanced` & `second_approve_same_proposal` refused).
   - 6. Authority, identity and scope: `fixed here` (signed `ApprovalMessage` over `proposal_digest()`, `source_a_ref`, `source_b_ref`, `merged_skill`, closure; pins & default unchanged).
   - 7. Fail closed at limits and on the unknown: `holds` (non-pending, missing source, or tampered bytes fail closed).
   - 8. What actually left, and to whom: `holds` (`merged_lineage == var_a | var_b` preserves `provider_egress=False` taint; `check_project_content` enforced).
   - 9. The world outside the daemon: `holds` (no harness files created; pins intact).
   - 10. Evidence and oracles: `fixed here` (6 negative cases + replay check + `drop_source_head_guard_on_merge_approve` mutant killed).
   - 11. The document agrees with itself: `fixed here` (§6 and §8 updated).

### Fix Notes — Minors M1–M4
- **M1 (Lens 10 — backend-driven `capture_state`):** Invariant: state snapshot helpers must observe ACL enforcement through the backend API rather than duplicating policy rules. Fixed `capture_state(repo_principals=...)` to probe `read_evidence` directly; `leak_repo_x_evidence_after_promotion` mutant now killed inside `assert_batch_promotion_transition` as well as direct reads. Sibling tables (`skills`, `owner_heads`, `owner_defaults`, `repo_pins`) are direct state projections.
- **M2 (Lens 10 — Q25 positive twin):** Invariant: every negative path-ban test needs a positive twin proving legitimate non-skill targets succeed. Added `checkout / "CLAUDE.md"` positive proposal in `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`.
- **M3 (Lens 4 — quarantine across all read paths):** Invariant: quarantine must block every read and nomination path, not only direct artifact reads. Updated `test_quarantine_blocks_across_all_scopes_and_pins` to verify `get_artifact` (explicit & delivery), `prepare_task`, `search_knowledge`, and `promotion_queue`.
- **M4 (Lens 11 — document alignment):** Invariant: cited requirement documents in test docstrings and notes must distinguish in-repo paths from external plan documents. Updated `test_sp4_skill_promotion.py` docstring and §1 of this note to cite exact in-repo paths and note the SP4 plan is external to `33f017f`.
