# SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope)

**Date:** 2026-12-06 · **Baseline:** `33f017f` · **Scope:** **`fixture`** (`SP4_PROMOTION_SCOPE = "fixture"`)

## 1. Explicit Scope Notice (`fixture` vs `native`)

- **Scope:** Strictly **`fixture`** only (`tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py`).
- SP3 skill storage tables (`SkillVersion`, `SkillPin`, `SkillUsage`, `ReadAck`, `SkillRef` with `revision_epoch`) and SP4-4 production `application/skill_promotion.py` do not exist yet on baseline `33f017f`.
- **Requirement sources in this checkout:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`, `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`, and `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md` (note: the SP4 implementation plan file is external to this `33f017f` checkout).
- **Reusability:** `PromotionBackendProtocol`, `SkillRef`, `CanonicalPromotionManifest`, `build_batch_promotion_manifest`, `build_promotion_approval_message`, `build_repo_xy_batch_dataset`, `assert_promotion_state_unchanged`, and `assert_batch_promotion_transition` are isolated from storage internals so the same oracle tests can execute against real SP3+SP4 transaction APIs once SP3 lands. Note that `capture_state(repo_principals=...)` probes `read_evidence` directly through the backend contract instead of deriving ACL booleans from internal dictionaries.
- **Native production check already exercised:** `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` exercises the real `superbrain.core.proposals.assert_not_skill_or_internal_target` and `superbrain.application.review_apply.ReviewApplyService.create_proposal` against real SQLite/policy storage (`trusted_tmp`), including a non-skill positive twin (`CLAUDE.md`).

## 2. Repo X / Repo Y 2-Skill Batch Dataset

All identities below are synthetic fixture identities under `store_id = "store-sp4-4-fixture"`, `owner_id = "owner-dan"` (with `other_owner_id = "owner-mallory"` for cross-owner isolation), registered checkouts `chk-x-1` / `chk-y-1` / `chk-other-1`, and principals `p-x-claude` (`mac-x`), `p-y-codex` (`mac-y`), and `p-other-claude` (`mac-z`):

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
| Resource closure (`closure_resource_digests`) | Sorted canonical `ResourceDigest` tuple | Identical `closure_resource_digests` and exact returned `resources` bytes |
| `owner_head[(owner-dan, grp-alpha, var-alpha-main)]` | Absent (`None`) | `(skill-alpha, 1, 2, D_alpha2)` |
| `owner_head[(owner-dan, grp-beta, var-beta-main)]` | Absent (`None`) | `(skill-beta, 1, 1, D_beta1)` |
| `repo-x` `SkillPin[(owner-dan, repo-x, grp-alpha)]` | `(skill-alpha, 1, 1, D_alpha1)` | **Unchanged** `(skill-alpha, 1, 1, D_alpha1)` (`prepare_task` for X keeps serving v1) |
| `repo-y` visibility (`prepare_task`, `search_knowledge`, `get_artifact`) | Denied (`[]` / `NOT_FOUND` on all X skills) | Reads exact `alpha_v2` & `beta_v1` closures with `scope="owner"`, `promoted=True`; `gamma_v1` still `NOT_FOUND` |
| `owner-mallory` (`repo-other`) visibility | Denied (`NOT_FOUND`) | Denied (`NOT_FOUND`) |
| Source evidence ACL (`ev-alpha-1/2`, `ev-beta-1`) | `repo-x`: `allowed`; `repo-y`: `not_found` | `repo-x`: `allowed`; `repo-y`: **`not_found`** (verified both via `capture_state` and direct post-commit `read_evidence` calls) |
| Challenge nonce state (`issued_nonces` / `consumed_nonces`) | Issued server challenge bound to subject/action/risk/trust/expiry, unspent | Server nonce spent atomically only after all batch item validations pass |

## 4. Canonical Batch Promotion Manifest: `spec_locked` vs `pending_§19`

Defined in `MANIFEST_FIELD_TAGS` in `tests/support/sp4_promotion_fixtures.py`:

| Field | Classification | Specification / Decision Basis |
|---|---|---|
| `store_id` | `spec_locked` | §11.3 `ApprovalMessage.store_id` (checked on both `manifest.store_id` and `approval.store_id`) |
| `owner_id` | `spec_locked` | §8.7 & §11.3 `ApprovalMessage.owner_id` |
| `target_scope` | `spec_locked` | §8.7 promotion target scope (`"owner"`) |
| `items[].skill_ref` | `spec_locked` | §8.7 & §8.8 full 4-tuple `(skill_id, revision_epoch, revision, digest)` |
| `items[].group_id`, `items[].variant_id` | `spec_locked` | §8.8 head scope key `(group, variant, scope, repo)` |
| `items[].closure_resource_digests` | `spec_locked` | §11.3 full digest closure of all accompanying resources |
| `envelope.action` | `spec_locked` | §11.3 `ApprovalAction.SKILL_PROMOTE` (also reused with distinct `canonical_digest` subjects for default switch / merge until dedicated sub-actions lock in §19) |
| `envelope.risk_level` | `spec_locked` | §11.3 server-classified risk (`high` via `c6` component in fixture envelope) |
| `envelope.risk_policy_version`, `subject_revision` | `spec_locked` | §11.3 `RISK_POLICY_VERSION` fence and monotonic `subject_revision` equality |
| `envelope.trust_generation`, `nonce`, `expires_at` | `spec_locked` | §11.3 server-issued `IssuedNonce` binding, `issued_at <= now < expires_at`, single-use replay fence |
| `schema_version` (`1`) | **`pending_§19`** | SP4-0 note §3 #5 proposed canonical manifest version |
| `source_repo_id` | **`pending_§19`** | SP4-0 note §3 #5 proposed single-origin repo binding per batch |
| `items` canonical sort order | **`pending_§19`** | Deterministic sort by `SkillRef.sort_key()` (item tuple itself is `spec_locked`) |
| `items[].expected_owner_head_ref` | **`pending_§19`** | SP4-0 note §3 #5 proposed optimistic concurrency precondition on owner head |

## 5. Atomic Whole-Batch Refusal Matrix

Every case signs a server-issued approval for 2 skills (`skill-alpha` v2 + `skill-beta` v1), mutates **one** condition, invokes `commit_batch_promotion`, asserts BOTH the exact `ErrorCode` AND exact reason substring, and asserts `assert_promotion_state_unchanged(before, after)` (including `skills`, `project_heads`, `owner_heads`, `owner_defaults`, `repo_pins`, `variant_activity`, `issued_nonces`, `consumed_nonces`, `quarantined_digests`, and evidence ACLs):

| Case / Mutation | Test Function | Asserted `(ErrorCode, reason)` | Verified Outcome |
|---|---|---|---|
| `revision_epoch` changed on item 2 after restore (`epoch 1 -> 2`, same revision & digest; item 1 survives at `epoch=1`) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "skill_ref_missing_or_epoch_changed:skill-beta")` | Item 2 refused; both stay `project`; fresh approval with `(alpha@e1, beta@e2)` succeeds (positive twin) |
| Resource bytes/digest mutated on item 2 (`examples.md` tampered) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "resource_closure_changed:skill-beta")` | Both items stay `project`; no partial commit |
| Source head revision advanced (`beta_v1 -> beta_v2`) | `test_atomic_whole_batch_refusal_matrix[head_revision_source_advanced]` | `(REVISION_CONFLICT, "source_head_revision_changed:skill-beta")` | Refused; no state change |
| Target `owner_head` changed after signing (`expected_owner_head_ref` mismatch) | `test_atomic_whole_batch_refusal_matrix[owner_head_expected_conflict]` | `(REVISION_CONFLICT, "owner_head_mismatch:skill-beta")` | Refused; no state change |
| Signer revoked (without bumping `trust_generation`) | `test_atomic_whole_batch_refusal_matrix[signer_revoked]` | `(UNAUTHENTICATED, "signer_revoked")` | Refused; no state change |
| `trust_generation` bumped (signer still active) | `test_atomic_whole_batch_refusal_matrix[trust_generation_bumped]` | `(REVISION_CONFLICT, "trust_generation_mismatch")` | Refused; no state change |
| Signature tampered | `test_atomic_whole_batch_refusal_matrix[signature_tampered]` | `(UNAUTHENTICATED, "invalid_approval_signature")` | Refused; no state change |
| Exact expiry instant (`now == expires_at`) | `test_atomic_whole_batch_refusal_matrix[exact_expiry_instant]` | `(REVISION_CONFLICT, "approval_expired")` | Refused; no state change |
| Approval expired (`now > expires_at`) | `test_atomic_whole_batch_refusal_matrix[approval_expired]` | `(REVISION_CONFLICT, "approval_expired")` | Refused; no state change |
| Approval before `issued_at` (`now < issued_at`) | `test_atomic_whole_batch_refusal_matrix[before_issued_at]` | `(REVISION_CONFLICT, "approval_not_yet_valid")` | Refused; no state change |
| Caller-invented unissued nonce | `test_atomic_whole_batch_refusal_matrix[unissued_nonce]` | `(UNAUTHENTICATED, "unissued_nonce")` | Refused; no state change |
| Nonce replayed | `test_atomic_whole_batch_refusal_matrix[nonce_replayed]` | `(REVISION_CONFLICT, "nonce_already_consumed")` | Refused; no state change |
| Server nonce bound to different subject (`nonce_binding_mismatch`) | `test_atomic_whole_batch_refusal_matrix[nonce_binding_mismatch]` | `(REVISION_CONFLICT, "nonce_binding_mismatch")` | Refused; no state change |
| Risk policy version mismatch (`risk_policy_version=2`) | `test_atomic_whole_batch_refusal_matrix[risk_policy_version_mismatch]` | `(UNSUPPORTED_VERSION, "risk_policy_version_mismatch")` | Refused; no state change |
| Subject revision mismatch (`subject_revision=2`) | `test_atomic_whole_batch_refusal_matrix[subject_revision_mismatch]` | `(REVISION_CONFLICT, "subject_revision_mismatch")` | Refused; no state change |
| Manifest store ID mismatch (`store-foreign`) | `test_atomic_whole_batch_refusal_matrix[manifest_store_id_mismatch]` | `(INVALID_INPUT, "manifest_store_id_mismatch")` | Refused; no state change |
| Wrong approval action (`SKILL_ACTIVATE` instead of `SKILL_PROMOTE`) | `test_atomic_whole_batch_refusal_matrix[wrong_action]` | `(REVISION_CONFLICT, "approval_action_mismatch")` | Refused; no state change |
| Repo policy `manual_submission_enabled=False` | `test_atomic_whole_batch_refusal_matrix[policy_disabled]` | `(POLICY_UNAVAILABLE, "repo_policy_disabled")` | Refused; no state change (verified retryable with same signed approval in F8 test) |
| Policy store locked after restore (`policy_locked=True`) | `test_atomic_whole_batch_refusal_matrix[policy_locked]` | `(POLICY_UNAVAILABLE, "policy_locked")` | Refused; no state change |
| `project-content` fail: repo identifier in `SKILL.md` (`repo-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_repo_name]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:forbidden_identifier:repo-x")` | Refused; no state change |
| `project-content` fail: machine ID in accompanying `examples.md` (`mac-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_accompanying_machine_id]` | `(INVALID_INPUT, "project_content_rejected:examples.md:forbidden_identifier:mac-x")` | Refused; no state change |
| `project-content` fail: arbitrary POSIX path in `checklist.md` (`/root/.ssh/...`) | `test_atomic_whole_batch_refusal_matrix[project_content_accompanying_abs_posix]` | `(INVALID_INPUT, "project_content_rejected:checklist.md:absolute_path")` | Refused; no state change |
| `project-content` fail: absolute Windows path in `SKILL.md` (`D:\...`) | `test_atomic_whole_batch_refusal_matrix[project_content_abs_path]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:absolute_path")` | Refused; no state change |
| `project-content` fail: secret / `<private>` via `PrivacyFilter` | `test_atomic_whole_batch_refusal_matrix[project_content_secret]` | `(INVALID_INPUT, "project_content_rejected:privacy_filter_redacted")` | Refused; no state change |
| Resource digest quarantined in batch | `test_atomic_whole_batch_refusal_matrix[resource_quarantined]` | `(QUARANTINED, "resource_quarantined:skill-beta")` | Refused; no state change |
| Skill revision digest quarantined directly | `test_atomic_whole_batch_refusal_matrix[skill_digest_quarantined]` | `(QUARANTINED, "resource_quarantined:skill-beta")` | Refused; no state change (plus `test_quarantine_blocks_across_all_scopes_and_pins`) |
| Lineage evidence revoked (`ev-beta-1`) | `test_atomic_whole_batch_refusal_matrix[lineage_restricted]` | `(QUARANTINED, "lineage_restricted:skill-beta")` | Refused; no state change |
| Wrong `target_scope` (`PUBLIC` instead of `OWNER`) | `test_atomic_whole_batch_refusal_matrix[wrong_target_scope]` | `(INVALID_INPUT, "invalid_target_scope")` | Refused; no state change |
| Wrong `source_repo_id` (`repo-y` for `repo-x` skills) | `test_atomic_whole_batch_refusal_matrix[wrong_source_repo]` | `(INVALID_INPUT, "source_repo_mismatch:skill-alpha")` | Refused; no state change |
| Mixed-repo batch (`alpha` from `repo-x`, `y_rec` from `repo-y`) | `test_atomic_whole_batch_refusal_matrix[mixed_repo_batch]` | `(INVALID_INPUT, "source_repo_mismatch:skill-y-only")` | Refused; no state change |
| Cross-owner item (`owner-mallory` item claiming `source_repo_id=repo-x`) | `test_atomic_whole_batch_refusal_matrix[wrong_owner_item]` | `(NOT_FOUND, "wrong_owner:skill-alien")` | Refused; no state change |
| Non-active revision (`status=PENDING_APPROVAL`) | `test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]` | `(REVISION_CONFLICT, "skill_not_active:skill-script")` | Refused; no state change |
| Unactivated scripted resource (`status=ACTIVE` with `executable=True`) | `test_atomic_whole_batch_refusal_matrix[scripted_resource_unactivated]` | `(INVALID_INPUT, "unactivated_scripted_resource:skill-exec")` | Refused; no state change |
| Unsupported manifest `schema_version=99` | `test_atomic_whole_batch_refusal_matrix[unsupported_schema_version]` | `(UNSUPPORTED_VERSION, "unsupported_manifest_schema_version")` | Refused; no state change |

## 6. Variant Merge, Delivery Binding, Project-Content Sweep, and Parameterized §19 Thresholds

- **Variant Merge & Target Collision Protection:**
  - `test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion`: merge proposal contains unified diffs against **both** `var-a` (`diff_vs_a`) and `var-b` (`diff_vs_b`), binds full source refs + `merged_ref_digest` + `closure_resource_digests`, and sets `merged_lineage == var_a.lineage | var_b.lineage` (including `provider_egress=False` taint from `repo-y`, §20 case 97); before approval, variants/pins/default stay untouched; batch promotion rejects merge candidates.
  - `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`: `propose_variant_merge` refuses colliding `new_variant_id` with `var-a` (`owner_default`), `var-b`, third owner variant `var-c`, and project variant `var-proj`, plus colliding `new_skill_id`; concurrent pending proposals targeting `var-race` commit the first and refuse the second (`merge_target_variant_already_exists`) with unchanged state.
  - `test_approve_variant_merge_refuses_stale_quarantined_or_unsigned` (16 parameterized cases): checks live `owner_heads`, closure/bytes integrity (`merged_closure_mismatch`), live `executable`/`command_reference` on `merged_resources`, quarantine on newly added merged resource digest and `merged_ref_digest`, quarantine on source variants, post-proposal live `project-content` identifier failures in accompanying `examples.md`, single-use `pending_review`, signature/signer, server nonce/binding, `exact_expiry_instant`, `risk_policy_version`, and `subject_revision`.
- **Quarantine Scope (`test_quarantine_blocks_across_all_scopes_and_pins`):**
  - Quarantining either component digests or `SkillRef.digest` directly (`alpha_v2.ref.digest` in `OWNER` scope and `gamma_v1.ref.digest` as an eligible `PROJECT` head) redacts explicit and pre-existing `delivery_id` reads, excludes them from `prepare_task`, `search_knowledge`, and `promotion_queue`, and never falls back from pinned `alpha_v1`.
- **Delivery Binding & Stale Pin (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`):**
  - Enforces `(principal_id, repo_id, task_id, nominated SkillRef)` equality on `get_artifact(..., delivery_id=..., task_id=...)` (failing closed with `ErrorCode.NOT_FOUND` on mismatched `task_id`, omitted `task_id`, out-of-delivery ref, or other principal/repo), and returns `no_longer_eligible` after `repo-x` pin changes while explicit read still works.
- **Full §8.7 Project-Content Gate Sweep:**
  - `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (8 parameterized snippets inside `checklist.md` & `examples.md`) + `test_default_switch_rejects_accompanying_resource_forbidden_identifier` cover `mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1`, `/root/...`, `/data/...`, `/workspace/...`, and `/app/...` across batch promotion, variant merge, and default switch.
- **Q25 Harness Skill Directory Pre-Approval Ban (`test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`):**
  - Positive twin (`checkout / "CLAUDE.md"`) succeeds (`1` pending proposal), while real `assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal` reject checkout-relative and home-relative harness skill paths with `ErrorCode.UNSAFE_PATH` and `0` files on disk.
- **Parameterized `default` Evidence Boundaries (`pending_§19` defaults: `min_read_acks=5`, `min_distinct_repos=2` / `min_distinct_tasks_single_repo=3`, `require_non_inferior_success_rate=True`):**
  - `test_default_switch_threshold_boundary_read_ack_only`: parameterized over `threshold_n in [5, 3]` and `offset in [-1, 0, 1]`; counts only deduplicated `mcp_delivery` events on exact head `SkillRef` with `ServedReceipt` + `ReadAck`; pins stay stable.
  - `test_default_switch_isolates_acks_and_rates_to_exact_head_ref`: surviving `OWNER/ACTIVE` older revisions never donate `ReadAck`s or success-rate failures to the current `owner_head` (same-epoch and post-restore).
  - `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` (15 parameterized refusal cases): asserts exact `(ErrorCode, reason)`, `assert_promotion_state_unchanged`, and stable `repo-x` pin across stale state, resource/skill-digest quarantine, and challenge-envelope failures.
- **Parameterized `dormant` Idle Boundaries (`pending_§19` default: `idle_days=90`):**
  - `test_dormant_idle_threshold_and_restore_without_shifting_pins` (`idle_days_threshold in [90, 30]`, `offset in [-1, 0, 1]`) and `test_dormant_pin_isolated_from_active_default_and_unauthorized_restore_rejected`.
- **Refusal Nonce Preservation (`test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`):**
  - Proves late post-verification refusals on batch promotion, variant merge, and default switch leave `consumed_nonces` untouched and allow the identical signed approval to succeed once the blocking condition is resolved.

## 7. TDD RED, Gates & Behavioral Mutation Receipts

- **Initial RED (stubbed `FixturePromotionStore` baseline):** `37 failed, 2 passed` on `tests/integration/test_sp4_skill_promotion.py` (`NotImplementedError("stub baseline")`).
- **GREEN & Architecture Gates (Python 3.14.3 & Python 3.11.9):**
  - `uv sync --frozen --offline`: synced cleanly.
  - `.venv\Scripts\ruff.exe check src tests scripts`: `All checks passed!`
  - `.venv\Scripts\mypy.exe src tests scripts`: `Success: no issues found in 569 source files`
  - `.venv\Scripts\lint-imports.exe`: `Analyzed 276 files, 1874 dependencies. Contracts: 2 kept, 0 broken.`
  - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py` (Python 3.14.3): `105 passed` (`96` tests in `tests/integration/test_sp4_skill_promotion.py` + `9` in `tests/architecture/test_imports.py`).
  - Isolated Python 3.11.9 (`venv311` with `PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `105 passed`.
- **Isolated Behavioral Mutations (23/23 killed at target assertions in temp copies):**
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
  13. `accept_exact_expiry_instant` -> KILLED (`test_atomic_whole_batch_refusal_matrix[exact_expiry_instant]`).
  14. `drop_issued_nonce_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[unissued_nonce]`).
  15. `drop_risk_policy_version_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[risk_policy_version_mismatch]`).
  16. `drop_manifest_store_id_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[manifest_store_id_mismatch]`).
  17. `consume_nonce_before_batch_validation` -> KILLED (`test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`).
  18. `drop_read_ack_head_ref_check` -> KILLED (`test_default_switch_isolates_acks_and_rates_to_exact_head_ref`).
  19. `drop_merge_target_unused_check` -> KILLED (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`).
  20. `drop_skill_digest_quarantine_check` -> KILLED (`test_quarantine_blocks_across_all_scopes_and_pins`).
  21. `drop_merge_output_exec_and_quarantine_check` -> KILLED (`test_approve_variant_merge_refuses_stale_quarantined_or_unsigned` — 5 failed cases).
  22. `drop_machine_id_from_forbidden_idents` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`).
  23. `drop_delivery_task_id_check` -> KILLED (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`).

## 8. Review Remediation Fix Notes (3-Part Notes) & 11-Lens Check

### Stage-1 Fix Notes (Round-1 `@reviewer` F1–F4, M1–M4)

#### Stage-1 F1 (Lens 2 + Lens 10: Preserve commit-time `revision_epoch` on surviving items)
1. **Invariant:** A committed skill revision retains the `revision_epoch` in which it was committed; refusal must come from the target ref no longer existing or no longer matching the manifest/head, never from comparing every item's epoch against the store's current `restore_epoch`.
2. **Sibling sweep:** Checked `_validate_promotion_item` (fixed here), `prepare_task` / `search_knowledge` / `get_artifact` (look up by exact `SkillRef` without filtering against `restore_epoch` — holds), `_valid_read_ack_events` (matches exact `head_ref` — holds), `approve_variant_merge` (uses source `SkillRef`s across epochs — holds), and `apply_default_switch` (pins exact `candidate_ref` — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validation precedes writes).
   2. Restore, rollback, migration: `fixed here` (surviving epoch-1 item promotes with epoch-2 item on fresh approval).
   3. Old binaries/data, version fences: `holds` (`schema_version` fence enforced).
   4. Every path to same invariant: `holds` (promotion, delivery, read, search, default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store).
   6. Authority, identity, scope: `holds` (fresh approval required post-restore).
   7. Fail closed at limits/unknown: `holds` (missing/replaced `SkillRef` raises `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (evidence stays private to `repo-x`).
   9. World outside daemon: `not applicable` (in-memory store epoch).
   10. Evidence and oracles: `fixed here` (positive twin added; refusal asserts `skill-beta`).
   11. Document agrees with itself: `fixed here` (§5 and §7 updated).

#### Stage-1 F2 (Lens 10 + Lens 11: Unshadowed refusal guards & exact `(code, reason)` oracle assertions)
1. **Invariant:** Every negative case in a refusal matrix must fail solely at its own guard and assert the exact expected error code and reason so dropping any single guard kills its corresponding test row.
2. **Sibling sweep:** Checked `revoke_signer` (fixed here: detached from `trust_generation`), `wrong_owner_item` (fixed here: `source_repo_id=refs.repo_x`), `pending_approval_scripted_item` vs `scripted_resource_unactivated` (split), plus merge and default-switch matrices (exact `(ErrorCode, reason)` asserted).
3. **Lens table:**
   1. Crash between durable steps: `holds` (all matrix rows assert `assert_promotion_state_unchanged`).
   2. Restore, rollback, migration: `holds` (`trust_generation_bumped`, `policy_locked` distinct).
   3. Old binaries/data, version fences: `holds` (`unsupported_schema_version` asserts `UNSUPPORTED_VERSION`).
   4. Every path to same invariant: `holds` (shared `_verify_signed_approval` across all 3 approval operations).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture).
   6. Authority, identity, scope: `fixed here` (unshadowed auth/owner/status/action assertions).
   7. Fail closed at limits/unknown: `holds` (every error path asserts exact code & reason).
   8. What actually left and to whom: `holds` (`project_content_*` and `lineage_restricted` distinct).
   9. World outside daemon: `not applicable` (in-memory fixture).
   10. Evidence and oracles: `fixed here` (per-guard mutants killed).
   11. Document agrees with itself: `fixed here` (§5 matches code).

#### Stage-1 F3 (Lens 6: Full-identifier approval & live precondition recheck for `apply_default_switch`)
1. **Invariant:** An owner-default change approval must bind the full immutable identifiers of both candidate and current default along with exact counts and closure digests, and all preconditions must be re-read live at apply time before mutating state.
2. **Sibling sweep:** Checked `DefaultSwitchProposal.proposal_digest()`, `build_default_switch_approval_message`, `apply_default_switch` (all fixed here), `commit_batch_promotion` (holds), and `approve_variant_merge` (fixed under Stage-1 F4).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede `consumed_nonces` and `owner_defaults` write).
   2. Restore, rollback, migration: `fixed here` (`candidate_epoch_changed_same_digest`, `policy_locked`).
   3. Old binaries/data, version fences: `holds` (`threshold_config` serialized canonically).
   4. Every path to same invariant: `holds` (`evaluate_default_switch` and `apply_default_switch` aligned).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; stale head checks tested).
   6. Authority, identity, scope: `fixed here` (signed `ApprovalMessage` binds refs and closure).
   7. Fail closed at limits/unknown: `holds` (`threshold_no_longer_met` fails closed).
   8. What actually left and to whom: `holds` (`check_project_content` rechecked at apply time).
   9. World outside daemon: `holds` (`repo-x` `SkillPin` untouched).
   10. Evidence and oracles: `fixed here` (refusal matrix + `drop_default_changed_guard_on_default_switch` killed).
   11. Document agrees with itself: `fixed here` (§4 and §6 updated).

#### Stage-1 F4 (Lens 6 + §8.7: Signed approval & live recheck for `approve_variant_merge`)
1. **Invariant:** No merged skill revision may enter `owner` scope without a valid signed approval binding its exact merged digest, resource closure, lineage union, and full source variant refs, rechecked against live store state at commit time.
2. **Sibling sweep:** Checked `propose_variant_merge`, `build_variant_merge_approval_message`, `approve_variant_merge` (fixed here), `commit_batch_promotion` (holds), and `apply_default_switch` (fixed under Stage-1 F3).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede proposal update and `add_skill`).
   2. Restore, rollback, migration: `holds` (`merged_ref` committed at `restore_epoch`; `trust_generation` and `policy_locked` checked).
   3. Old binaries/data, version fences: `holds` (canonical digest envelope).
   4. Every path to same invariant: `holds` (cannot promote owner variants via batch promotion).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; stale head & double-approve refused).
   6. Authority, identity, scope: `fixed here` (signed `ApprovalMessage` required; pins/defaults unchanged).
   7. Fail closed at limits/unknown: `holds` (non-pending/missing/tampered fail closed).
   8. What actually left and to whom: `holds` (union lineage preserves `provider_egress=False` taint; `check_project_content` checked).
   9. World outside daemon: `holds` (no harness writes; pins intact).
   10. Evidence and oracles: `fixed here` (refusal matrix + `drop_source_head_guard_on_merge_approve` killed).
   11. Document agrees with itself: `fixed here` (§6 and §8 updated).

#### Stage-1 M1 (Lens 10: Backend-driven `capture_state`)
1. **Invariant:** State snapshot helpers must observe ACL enforcement through the backend API rather than duplicating policy rules.
2. **Sibling sweep:** Checked `capture_state(repo_principals=...)` (fixed here to probe `read_evidence`), `skills`, `owner_heads`, `project_heads`, `owner_defaults`, and `repo_pins` (direct state projections — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only snapshot).
   2. Restore, rollback, migration: `holds` (reads live store state post-restore).
   3. Old binaries/data, version fences: `not applicable` (test oracle helper).
   4. Every path to same invariant: `holds` (used by `assert_batch_promotion_transition` and `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded helper).
   6. Authority, identity, scope: `fixed here` (observes ACL via caller principals).
   7. Fail closed at limits/unknown: `holds` (missing evidence yields `ACLOutcome(allowed=False)` only on `NOT_FOUND`).
   8. What actually left and to whom: `fixed here` (`leak_repo_x_evidence_after_promotion` mutant killed).
   9. World outside daemon: `not applicable` (in-memory store probe).
   10. Evidence and oracles: `fixed here` (oracle checks live ACLs).
   11. Document agrees with itself: `holds` (§1 & §7 describe backend probe).

#### Stage-1 M2 (Lens 10: Q25 positive twin)
1. **Invariant:** Every negative path-ban test needs a positive twin proving legitimate non-skill targets succeed.
2. **Sibling sweep:** Checked `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` (fixed here: `checkout / "CLAUDE.md"` succeeds) and `test_batch_approval_rejects_changed_epoch_or_resource` (already has positive twin — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (`ReviewApplyService.create_proposal` SQLite transaction).
   2. Restore, rollback, migration: `not applicable` (no schema/restore in test).
   3. Old binaries/data, version fences: `holds` (uses real `ManagedFormat.CLAUDE_MD`).
   4. Every path to same invariant: `holds` (`assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential setup).
   6. Authority, identity, scope: `holds` (repo-scoped instruction file vs banned harness skill dirs).
   7. Fail closed at limits/unknown: `holds` (all 7 banned harness skill dirs fail closed `UNSAFE_PATH`).
   8. What actually left and to whom: `holds` (0 files written on disk before approval).
   9. World outside daemon: `holds` (`trusted_tmp` real paths checked).
   10. Evidence and oracles: `fixed here` (positive twin verifies `1` pending proposal).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-1 M3 (Lens 4: Quarantine across all read paths)
1. **Invariant:** Quarantine must block every read and nomination path, not only direct artifact reads.
2. **Sibling sweep:** Checked `get_artifact` (explicit & delivery), `prepare_task`, `search_knowledge`, `promotion_queue`, and `commit_batch_promotion` (updated and verified in `test_quarantine_blocks_across_all_scopes_and_pins`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read/query filters).
   2. Restore, rollback, migration: `holds` (quarantine set persists across epochs).
   3. Old binaries/data, version fences: `not applicable` (digest-indexed).
   4. Every path to same invariant: `fixed here` (explicit, delivery, `prepare_task`, `search_knowledge`, `promotion_queue` checked).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous store queries).
   6. Authority, identity, scope: `holds` (both `PROJECT` and `OWNER`, pinned and unpinned).
   7. Fail closed at limits/unknown: `holds` (pinned quarantined variant does not fall back).
   8. What actually left and to whom: `holds` (`resources == {}` on `redacted`).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (verified empty resources and excluded nominations).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-1 M4 (Lens 11: Document alignment)
1. **Invariant:** Cited requirement documents in test docstrings and notes must distinguish in-repo paths from external plan documents.
2. **Sibling sweep:** Checked `test_sp4_skill_promotion.py` module docstring and §1 of this design note (both fixed here); checked `sp4_promotion_fixtures.py` module docstring (references spec/O9 note — holds).
3. **Lens table:**
   1–10. Lenses 1–10: `not applicable` (documentation path metadata change only).
   11. Document agrees with itself: `fixed here` (explicit note that SP4 plan is external to `33f017f`).

---

### Stage-2 Fix Notes (Round-2 `@codex-reviewer` `#16`: F1–F8, M1–M2)

#### Stage-2 F1 (Lens 3, 5, 6: Server-issued challenge binding, strict expiry, policy version & store fences)
1. **Invariant:** Every approval must match a live, unspent, server-issued challenge for the exact store, policy version, and subject before its expiry instant.
2. **Sibling sweep:** Checked `FixturePromotionStore.issue_nonce` (added here returning `IssuedNonce` and storing `(issued, issued_at)` in `issued_nonces`), `_verify_signed_approval` (fixed here: enforces `RISK_POLICY_VERSION`, `expected_subject_revision`, `issued_nonces` existence & exact `(action, subject_id, risk_level, trust_generation, expires_at)` binding, `issued_at <= now < expires_at` rejecting exact expiry `now >= approval.expires_at`), `commit_batch_promotion` (fixed here: enforces `manifest.store_id == self.store_id` directly), `approve_variant_merge` & `apply_default_switch` (both delegate to `_verify_signed_approval` using `self.store_id` — holds), `_signed_batch` / `_signed_merge` / `_signed_default_switch` test helpers (fixed here: issue challenges via `store.issue_nonce`), and `MANIFEST_FIELD_TAGS` (added `envelope.risk_policy_version` and `envelope.subject_revision`).
3. **Lens table (fixture store, `_verify_signed_approval`, and F1 tests):**
   1. Crash between durable steps: `holds` (challenge verification precedes all state writes and `consumed_nonces` updates).
   2. Restore, rollback, migration: `holds` (`trust_generation` mismatch against both `approval` and `issued.trust_generation` checked).
   3. Old binaries/data, version fences: `fixed here` (`RISK_POLICY_VERSION` and `subject_revision` fences enforced and tested).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch all enforce server-issued nonces, exact expiry, policy version, and subject revision).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`now >= approval.expires_at` rejects exact cutoff instant and `now < issued_at` rejects pre-issuance clocks).
   6. Authority, identity, scope: `fixed here` (`manifest.store_id != self.store_id` and `nonce_binding_mismatch` fail closed; caller-invented nonces refused `UNAUTHENTICATED`).
   7. Fail closed at limits/unknown: `fixed here` (unknown nonce raises `UNAUTHENTICATED`, boundary `now == expires_at` raises `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (rejected approvals release no promoted/merged skills or nonces).
   9. World outside daemon: `not applicable` (in-memory challenge table aligned to `src/superbrain/storage/_policy_approvals.py`).
   10. Evidence and oracles: `fixed here` (F1 rows added to all 3 refusal matrices; `accept_exact_expiry_instant`, `drop_issued_nonce_check`, `drop_risk_policy_version_check`, `drop_manifest_store_id_check` mutants killed).
   11. Document agrees with itself: `fixed here` (§4, §5, §6, §7 updated).

#### Stage-2 F2 (Lens 2, 6, 10: Exact `head_ref` attribution for default-switch `ReadAck`s and success rates)
1. **Invariant:** Default-switch `ReadAck` evidence and success rates must be attributed strictly to the exact candidate and incumbent `SkillRef`s bound in the proposal/approval, never to older surviving revisions of the same variant.
2. **Sibling sweep:** Checked `_valid_read_ack_events` (fixed here: takes `expected_ref` and filters strictly `ev.skill_ref == head_ref`), `evaluate_default_switch` (fixed here: counts ignored events only against `cand_head_ref`, evaluates candidate against `cand_head_ref` and incumbent against `current_default_ref`, sets `distinct_tasks = len({(ev.repo_id, ev.task_id) ...})`), `apply_default_switch` (re-invokes live `evaluate_default_switch` after verifying `cand_head_ref == proposal.candidate_ref` and `live_default_ref == proposal.current_default_ref` — holds), and `sweep_dormant_variants` (already checks only `owner_heads` — holds).
3. **Lens table (`_valid_read_ack_events` and `test_default_switch_isolates_acks_and_rates_to_exact_head_ref`):**
   1. Crash between durable steps: `holds` (read-only evaluation; commit waits for `apply_default_switch`).
   2. Restore, rollback, migration: `fixed here` (surviving pre-restore `OWNER/ACTIVE` revision `v1` and same-epoch `v1` both yield `0` ReadAcks for new `v2` / post-restore `ep2` head; incumbent `v1` failures do not bleed into `v2` rate).
   3. Old binaries/data, version fences: `holds` (full 4-tuple `SkillRef` equality includes `revision_epoch` & `revision`).
   4. Every path to same invariant: `holds` (both candidate and current default go through `_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `holds` (if head advances before apply, `candidate_head_or_epoch_changed` or `current_default_head_changed` fires).
   6. Authority, identity, scope: `holds` (active `OWNER` head required).
   7. Fail closed at limits/unknown: `holds` (`0` ReadAcks fails closed).
   8. What actually left and to whom: `holds` (repo pins remain exact).
   9. World outside daemon: `not applicable` (in-memory usage ledger).
   10. Evidence and oracles: `fixed here` (dedicated surviving-revision test + `drop_read_ack_head_ref_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 F3 (Lens 4, 6: Merge target variant and skill ID uniqueness)
1. **Invariant:** A variant merge must create a distinct new variant and must never overwrite an existing variant head or silently change the effective owner default without a separate default-switch approval.
2. **Sibling sweep:** Checked `_ensure_merge_target_unused` (added here checking `owner_defaults`, `owner_heads`, `project_heads`, and `skills` for `(owner_id, group_id, new_variant_id)` plus `skills` for `new_skill_id`), `propose_variant_merge` (fixed here: enforces `_ensure_merge_target_unused`), `approve_variant_merge` (fixed here: re-enforces `_ensure_merge_target_unused` live at commit time to block racing pending proposals), `commit_batch_promotion` (rejects `OWNER` items — holds), and `apply_default_switch` (mutates `owner_defaults` only via dedicated signed proposal — holds).
3. **Lens table (`_ensure_merge_target_unused` and `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`):**
   1. Crash between durable steps: `holds` (live target collision check runs before state updates).
   2. Restore, rollback, migration: `holds` (checks persisted `skills` across epochs as well as active heads).
   3. Old binaries/data, version fences: `holds` (checks any existing revision of `new_skill_id`).
   4. Every path to same invariant: `fixed here` (enforced at both proposal creation and merge approval).
   5. Concurrency, shutdown, cutoffs: `fixed here` (concurrent pending proposals targeting the same `new_variant_id` serialize cleanly: first approves, second fails closed).
   6. Authority, identity, scope: `fixed here` (existing `var-a`, `var-b`, `owner_default`, `var-c`, and `var-proj` cannot be overwritten via merge).
   7. Fail closed at limits/unknown: `holds` (raises `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (`owner_defaults` and `repo_pins` remain unchanged).
   9. World outside daemon: `not applicable` (in-memory merge store).
   10. Evidence and oracles: `fixed here` (collision + racing test + `drop_merge_target_unused_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 F4 (Lens 4, 7, 10: Quarantine on `SkillRef.digest` as well as component resources)
1. **Invariant:** Quarantining either a skill revision's own `SkillRef.digest` or any component resource digest must block promotion, queue nomination, search, and serving across all scopes and pins.
2. **Sibling sweep:** Replaced `_has_quarantined_resource` with `_is_quarantined` checking `rec.ref.digest in self.quarantined_digests` OR any `res.digest`; verified all callers: `promotion_queue`, `_candidate_for_group` (`prepare_task` pinned, default, and single active paths), `search_knowledge`, `get_artifact`, `_validate_promotion_item`, `approve_variant_merge` (source + merged `merged_ref_digest` + merged resources), `_valid_read_ack_events`, `evaluate_default_switch`, and `apply_default_switch` (all checked — holds).
3. **Lens table (`_is_quarantined`, `test_quarantine_blocks_across_all_scopes_and_pins`, batch/default matrices):**
   1. Crash between durable steps: `holds` (quarantine checks precede mutations).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` persists across epochs and snapshots).
   3. Old binaries/data, version fences: `not applicable` (content-addressed SHA-256 digests).
   4. Every path to same invariant: `fixed here` (`promotion_queue`, `prepare_task`, `search_knowledge`, explicit/delivery `get_artifact`, batch promotion, merge, default switch).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-quarantine `delivery_id` reads `redacted` post-quarantine).
   6. Authority, identity, scope: `holds` (blocks `PROJECT`, `OWNER`, pinned, and unpinned without fallback).
   7. Fail closed at limits/unknown: `fixed here` (both component digests and `rec.ref.digest` block completely).
   8. What actually left and to whom: `holds` (`resources == {}` on `redacted`).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (tested `gamma_v1.ref.digest` in `promotion_queue`, `alpha_v2.ref.digest` on pre-existing `delivery_id` & explicit read, `beta_v1.ref.digest` in batch matrix, `var_b.ref.digest` in default-switch matrix; `drop_skill_digest_quarantine_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 F5 (Lens 4, 6, 7: Live re-validation of merged output closure in `approve_variant_merge`)
1. **Invariant:** Merge approval must re-validate the live merged output closure at commit time—including resource quarantine, skill-digest quarantine, closure integrity, and non-executable/non-command metadata—not only the source variants.
2. **Sibling sweep:** Checked `propose_variant_merge` (already enforces scripted metadata and `check_project_content` — holds), `approve_variant_merge` (fixed here: rechecks `r.executable or r.command_reference`, `compute_skill_closure_digests(prop.merged_resources) == prop.closure_resource_digests`, `compute_skill_version_digest(...) == prop.merged_ref_digest`, `prop.merged_ref_digest in quarantined_digests` / any merged resource digest in `quarantined_digests`, `merged_lineage == var_a.lineage | var_b.lineage`, and live `check_project_content`), `_validate_promotion_item` (already checks closure, bytes, scripted metadata, quarantine, `project-content` — holds), and `apply_default_switch` (already checks live closure/bytes/quarantine/`project-content` — holds).
3. **Lens table (`approve_variant_merge` and F5 matrix cases):**
   1. Crash between durable steps: `holds` (all output checks precede `merge_proposals` and `skills` updates).
   2. Restore, rollback, migration: `holds` (checks live `quarantined_digests` & `repo_policies` at commit time).
   3. Old binaries/data, version fences: `holds` (`closure_resource_digests` + `merged_ref_digest` bound into signed message).
   4. Every path to same invariant: `fixed here` (both source variants AND new merged output closure rechecked live).
   5. Concurrency, shutdown, cutoffs: `holds` (post-proposal quarantine or registry updates caught at commit).
   6. Authority, identity, scope: `fixed here` (post-proposal `executable=True` or `command_reference=True` escalation rejected `unactivated_scripted_resource`).
   7. Fail closed at limits/unknown: `fixed here` (closure mismatch fails `INTEGRITY_FAILURE`; output quarantine fails `QUARANTINED`).
   8. What actually left and to whom: `fixed here` (newly registered identifiers / quarantined resources cannot ship via merge).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (5 new negative merge cases + `drop_merge_output_exec_and_quarantine_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 F6 (Lens 4, 8: Complete §8.7 project-content identifiers, arbitrary root paths, and L2 closure files)
1. **Invariant:** The owner-scope project-content gate must reject all §8.7 forbidden classes—absolute paths, repo names, machine names, and internal IDs—across every resource in the skill closure.
2. **Sibling sweep:** Checked `_forbidden_identifiers` (fixed here: includes `repo_id`s, `store_id`, `checkout_ids`, `evidence_id`s, `principal_id`s, `machine_id`s), `check_project_content` (fixed here: added `_ABS_POSIX_ROOT_RE` catching arbitrary POSIX root paths beyond the 9-dir allowlist and iterates over every resource in `resources` — `SKILL.md` and L2 files), `register_repo` & `build_repo_xy_batch_dataset` (records `registered_principals` and `checkout_ids`), and all 3 promotion/merge/default entry points (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` all pass `_forbidden_identifiers(owner_id)` — holds).
3. **Lens table (`check_project_content`, `_forbidden_identifiers`, F6 tests):**
   1. Crash between durable steps: `holds` (content scan precedes writes).
   2. Restore, rollback, migration: `holds` (live owner registry scanned at commit time).
   3. Old binaries/data, version fences: `holds` (applies uniformly to all resource formats).
   4. Every path to same invariant: `fixed here` (verified across batch promotion, merge proposal/approval, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous regex + `PrivacyFilter` check).
   6. Authority, identity, scope: `holds` (`owner` scope leak gate).
   7. Fail closed at limits/unknown: `fixed here` (arbitrary `/root/...`, `/data/...`, `/workspace/...`, `/app/...` fail closed alongside Windows/UNC paths).
   8. What actually left and to whom: `fixed here` (`mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1`, and paths in `checklist.md` / `examples.md` blocked).
   9. World outside daemon: `not applicable` (string/bytes scan; native `PrivacyFilter` reused).
   10. Evidence and oracles: `fixed here` (8-row L2 sweep + live merge/default tests + `drop_machine_id_from_forbidden_idents` mutant killed).
   11. Document agrees with itself: `fixed here` (§2, §5, §6, §7 updated).

#### Stage-2 F7 (Lens 4, 6, 10: Delivery `task_id` binding, §20 case 99)
1. **Invariant:** A delivery-mode read must verify the requesting `task_id` matches the delivery's bound `task_id` alongside `principal`, `repo_id`, and nominated `SkillRef`, returning `NOT_FOUND` on mismatch.
2. **Sibling sweep:** Checked `PromotionBackendProtocol.get_artifact` (fixed here: added `task_id: str | None = None`), `FixturePromotionStore.get_artifact` (fixed here: enforces `d_principal == principal.principal_id`, `d_repo == repo_id`, `task_id is not None`, `d_task == task_id`, `skill_ref in nominated`), `create_delivery` (stores `task_id` — holds), and all `get_artifact(..., delivery_id=...)` calls in `test_sp4_skill_promotion.py` (fixed here: pass explicit `task_id`).
3. **Lens table (`get_artifact`, `PromotionBackendProtocol`, delivery binding tests):**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (exact `SkillRef` still required).
   3. Old binaries/data, version fences: `not applicable` (fixture protocol updated alongside store).
   4. Every path to same invariant: `fixed here` (protocol signature and store implementation both bind `task_id`).
   5. Concurrency, shutdown, cutoffs: `holds` (two concurrent deliveries on same `(principal, repo_id)` stay isolated by `(delivery_id, task_id)`).
   6. Authority, identity, scope: `fixed here` (wrong `task_id`, `task_id=None`, out-of-delivery ref, and cross-principal/repo return `NOT_FOUND`).
   7. Fail closed at limits/unknown: `fixed here` (`delivery_id` without `task_id` fails `NOT_FOUND`).
   8. What actually left and to whom: `holds` (`0` bytes on mismatch or `no_longer_eligible`).
   9. World outside daemon: `not applicable` (in-memory delivery table).
   10. Evidence and oracles: `fixed here` (4-case negative binding loop + `drop_delivery_task_id_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 F8 (Lens 1, 10: Complete refusal-state oracle & unconsumed nonce preservation)
1. **Invariant:** Every refused mutation must preserve all mutating state—including `consumed_nonces`, `project_heads`, `variant_activity`, and `quarantined_digests`—and the test oracle must assert complete state preservation.
2. **Sibling sweep:** Checked `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged` (fixed here: added `project_heads`, `variant_activity`, `issued_nonces`, `consumed_nonces`, `quarantined_digests`), `commit_batch_promotion` / `approve_variant_merge` / `apply_default_switch` (all mutate `consumed_nonces` only AFTER all validations succeed — holds), and `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` (fixed here: now asserts `assert_promotion_state_unchanged` on every refusal).
3. **Lens table (`PromotionStateSnapshot`, `assert_promotion_state_unchanged`, refusal tests):**
   1. Crash between durable steps: `fixed here` (`consumed_nonces`, `project_heads`, `variant_activity`, `quarantined_digests`, and `issued_nonces` verified unchanged on every refusal).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` and `project_heads` covered across epochs).
   3. Old binaries/data, version fences: `holds` (`risk_policy_version`/`schema_version` refusals leave full snapshot unchanged).
   4. Every path to same invariant: `fixed here` (batch, merge, racing-merge, default-switch, and F6/retry refusals all assert complete snapshot preservation).
   5. Concurrency, shutdown, cutoffs: `holds` (`approval_expired` and `exact_expiry_instant` do not consume the nonce).
   6. Authority, identity, scope: `holds` (failed auth checks do not burn valid nonces or alter activity timestamps).
   7. Fail closed at limits/unknown: `holds` (all error paths roll forward zero mutations).
   8. What actually left and to whom: `holds` (ACLs and queues verified alongside tables).
   9. World outside daemon: `not applicable` (in-memory oracle snapshot).
   10. Evidence and oracles: `fixed here` (new `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry` + `consume_nonce_before_batch_validation` mutant killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 M1 (Lens 10: Exact returned bytes check on positive `get_artifact`)
1. **Invariant:** Positive `get_artifact` assertions must verify the exact expected closure filename-to-bytes mapping rather than only `status == "ok"` and absence of secret substrings.
2. **Sibling sweep:** Checked `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` (fixed here: asserts `read_res.resources == {res.name: res.content for res in promoted_rec.resources}` for both `alpha_v2` and `beta_v1`) and `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` (fixed here: asserts exact `d_ok.resources` mapping on delivery read).
3. **Lens table:**
   1–3. Lenses 1–3: `not applicable` (positive read oracle tightening).
   4. Every path to same invariant: `fixed here` (both explicit owner-scope read and delivery-mode read assert exact closure bytes).
   5–7. Lenses 5–7: `holds` (non-existent/unpromoted still raise `NOT_FOUND`).
   8. What actually left and to whom: `holds` (positive closure bytes verified free of `PRIVATE_EVIDENCE` & evidence IDs).
   9. World outside daemon: `not applicable` (in-memory read result).
   10. Evidence and oracles: `fixed here` (exact closure dict equality fails on `{}` or altered bytes).
   11. Document agrees with itself: `fixed here` (§3 updated).

#### Stage-2 M2 (Lens 11 / `AGENTS.md`: Complete 3-part fix notes for every finding)
1. **Invariant:** Every review finding—Major, Important, or Minor—must be documented with a complete 3-part fix note (`Invariant`, `Sibling sweep`, and 11-row `Lens table` covering any newly introduced test or code surface).
2. **Sibling sweep:** Expanded Stage-1 M1–M4 notes to full 3-part format with 11-row Lens tables and added complete 3-part fix notes for all Stage-2 findings (`F1`–`F8` and `M1`–`M2`) in §8; verified every matrix row count, test name, gate command, and mutant kill count against post-final-edit outputs.
3. **Lens table:**
   1–10. Lenses 1–10: `not applicable` (remediation documentation structure).
   11. Document agrees with itself: `fixed here` (all Stage-1 M1–M4 and Stage-2 F1–F8, M1–M2 notes include 3 parts + 11 rows matching observed code and runs).
