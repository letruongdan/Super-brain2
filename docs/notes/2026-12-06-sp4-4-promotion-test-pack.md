# SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope)

**Date:** 2026-12-06 · **Baseline:** `33f017f` · **Scope:** **`fixture`** (`SP4_PROMOTION_SCOPE = "fixture"`)

## 1. Explicit Scope Notice (`fixture` vs `native`)

- **Scope:** Strictly **`fixture`** only (`tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py`).
- SP3 skill storage tables (`SkillVersion`, `SkillPin`, `SkillUsage`, `ReadAck`, `SkillRef` with `revision_epoch`) and SP4-4 production `application/skill_promotion.py` do not exist yet on baseline `33f017f`.
- **Reusability:** `PromotionBackendProtocol`, `SkillRef`, `CanonicalPromotionManifest`, `build_batch_promotion_manifest`, `build_promotion_approval_message`, `build_repo_xy_batch_dataset`, `assert_promotion_state_unchanged`, and `assert_batch_promotion_transition` are isolated from storage internals so the same oracle tests can execute directly against real SP3+SP4 transaction APIs once SP3 lands.
- **Native production check already exercised:** `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` exercises the real `superbrain.core.proposals.assert_not_skill_or_internal_target` and `superbrain.application.review_apply.ReviewApplyService.create_proposal` against real SQLite/policy storage (`trusted_tmp`).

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
| Source evidence ACL (`ev-alpha-1/2`, `ev-beta-1`) | `repo-x`: `allowed`; `repo-y`: `not_found` | `repo-x`: `allowed`; `repo-y`: **`not_found`** (no evidence bytes/IDs leaked) |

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
| `envelope.action` | `spec_locked` | §11.3 `ApprovalAction.SKILL_PROMOTE` |
| `envelope.risk_level` | `spec_locked` | §11.3 server-classified risk (`low` for plain-text skills) |
| `envelope.trust_generation`, `nonce`, `expires_at` | `spec_locked` | §11.3 `ApprovalMessage` replay/expiry/trust binding |
| `schema_version` (`1`) | **`pending_§19`** | SP4-0 note §3 #5 proposed canonical manifest version |
| `source_repo_id` | **`pending_§19`** | SP4-0 note §3 #5 proposed single-origin repo binding per batch |
| `items` canonical sort order | **`pending_§19`** | Deterministic sort by `SkillRef.sort_key()` (item tuple itself is `spec_locked`) |
| `items[].expected_owner_head_ref` | **`pending_§19`** | SP4-0 note §3 #5 proposed optimistic concurrency precondition on owner head |

## 5. Atomic Whole-Batch Refusal Matrix

Every case signs a valid batch approval for 2 skills (`skill-alpha` v2 + `skill-beta` v1), mutates **one** condition, invokes `commit_batch_promotion`, expects a `BrainError`, and asserts `assert_promotion_state_unchanged(before, after)` proving **zero partial commit** (both `alpha_v2` and `beta_v1` stay `project`):

| Case / Mutation | Test Function | Expected Error | Verified Outcome |
|---|---|---|---|
| `revision_epoch` changed on item 2 after restore (`epoch 1 -> 2`, same revision & digest) | `test_batch_approval_rejects_changed_epoch_or_resource` | `REVISION_CONFLICT` / `NOT_FOUND` | Both items stay `project`; `owner_heads` & pins untouched |
| Resource bytes/digest mutated on item 2 (`examples.md` tampered) | `test_batch_approval_rejects_changed_epoch_or_resource` | `REVISION_CONFLICT` / `INTEGRITY_FAILURE` | Both items stay `project`; no partial commit |
| Source head revision advanced (`beta_v1 -> beta_v2`) | `test_atomic_whole_batch_refusal_matrix[head_revision_source_advanced]` | `REVISION_CONFLICT` | Refused; no state change |
| Target `owner_head` changed after signing (`expected_owner_head_ref` mismatch) | `test_atomic_whole_batch_refusal_matrix[owner_head_expected_conflict]` | `REVISION_CONFLICT` | Refused; no state change |
| Signer revoked (and `trust_generation` bumped) | `test_atomic_whole_batch_refusal_matrix[signer_revoked]` | `UNAUTHENTICATED` / `REVISION_CONFLICT` | Refused; no state change |
| Approval expired (`now > expires_at`) | `test_atomic_whole_batch_refusal_matrix[approval_expired]` | `REVISION_CONFLICT` | Refused; no state change |
| Nonce replayed | `test_atomic_whole_batch_refusal_matrix[nonce_replayed]` | `REVISION_CONFLICT` | Refused; no state change |
| Wrong approval action (`SKILL_ACTIVATE` instead of `SKILL_PROMOTE`) | `test_atomic_whole_batch_refusal_matrix[wrong_action]` | `REVISION_CONFLICT` | Refused; no state change |
| Repo policy `manual_submission_enabled=False` | `test_atomic_whole_batch_refusal_matrix[policy_disabled]` | `POLICY_UNAVAILABLE` | Refused; no state change |
| Policy store locked after restore (`policy_locked=True`) | `test_atomic_whole_batch_refusal_matrix[policy_locked]` | `POLICY_UNAVAILABLE` | Refused; no state change |
| `project-content` fail: repo identifier (`repo-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_repo_name]` | `INVALID_INPUT` | Refused; no state change |
| `project-content` fail: absolute path (`D:\...`) | `test_atomic_whole_batch_refusal_matrix[project_content_abs_path]` | `INVALID_INPUT` | Refused; no state change |
| `project-content` fail: secret / `<private>` via `PrivacyFilter` | `test_atomic_whole_batch_refusal_matrix[project_content_secret]` | `INVALID_INPUT` | Refused; no state change |
| Resource digest quarantined in batch | `test_atomic_whole_batch_refusal_matrix[resource_quarantined]` | `QUARANTINED` | Refused; no state change (plus `test_quarantine_blocks_across_all_scopes_and_pins`) |
| Wrong `target_scope` (`PUBLIC` instead of `OWNER`) | `test_atomic_whole_batch_refusal_matrix[wrong_target_scope]` | `INVALID_INPUT` | Refused; no state change |
| Wrong `source_repo_id` (`repo-y` for `repo-x` skills) | `test_atomic_whole_batch_refusal_matrix[wrong_source_repo]` | `INVALID_INPUT` | Refused; no state change |
| Mixed-repo batch (`alpha` from `repo-x`, `y_rec` from `repo-y`) | `test_atomic_whole_batch_refusal_matrix[mixed_repo_batch]` | `INVALID_INPUT` | Refused; no state change |
| Cross-owner item (`owner-mallory` skill in `owner-dan` batch) | `test_atomic_whole_batch_refusal_matrix[wrong_owner_item]` | `NOT_FOUND` | Refused; no state change |
| Unactivated scripted revision (`status=PENDING_APPROVAL`) | `test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]` | `REVISION_CONFLICT` | Refused; no state change |
| Unsupported manifest `schema_version=99` | `test_atomic_whole_batch_refusal_matrix[unsupported_schema_version]` | `UNSUPPORTED_VERSION` | Refused; no state change |

## 6. Variant Merge, Q25 Harness Skill Dir Ban, and Parameterized §19 Thresholds

- **Variant Merge (`test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion`):**
  - Merge proposal contains unified diffs against **both** `var-a` (`diff_vs_a`) and `var-b` (`diff_vs_b`) and `merged_lineage == var_a.lineage | var_b.lineage` (including `provider_egress=False` taint from `repo-y`, §20 case 97).
  - Before approval, both variants, both `SkillPin`s, and `owner_default` remain untouched; batch promotion rejects merge candidates (strictly separate flow).
  - Explicit merge approval creates the merged revision with `var_a.lineage | var_b.lineage` without shifting pins or `owner_default`.
- **Q25 Harness Skill Directory Pre-Approval Ban (`test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`):**
  - Uses real `assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal` to reject checkout-relative and home-relative paths under `.claude/skills`, `.codex/skills`, `.agents/skills`, `.gemini/skills`, `.gemini/antigravity/skills`, and `.gemini/config/skills` with `ErrorCode.UNSAFE_PATH`, leaving `0` proposals stored and `0` files created on disk.
- **Parameterized `default` Evidence Boundaries (`pending_§19` defaults: `min_read_acks=5`, `min_distinct_repos=2` / `min_distinct_tasks_single_repo=3`, `require_non_inferior_success_rate=True`):**
  - Parameterized over `threshold_n in [5, 3]` and `offset in [-1, 0, 1]`.
  - Counts **only** deduplicated `mcp_delivery` events with both valid `ServedReceipt` and `ReadAck`; `ServedReceipt`-only, `local_file`, `mcp_explicit`, duplicate `served_receipt_id` replays, insufficient repo/task diversity, and inferior success rates are rejected.
  - Approval of `DefaultSwitchProposal` updates `owner_defaults` for unpinned `repo-y` while keeping `repo-x`'s `SkillPin` pinned to its exact `SkillRef`.
- **Parameterized `dormant` Idle Boundaries (`pending_§19` default: `idle_days=90`):**
  - Parameterized over `idle_days_threshold in [90, 30]` and `offset in [-1, 0, 1]`.
  - `local_file` usage never resets the idle timer; `ServedReceipt`/`ReadAck` refreshes `variant_activity`.
  - At `d - 1` days, variant stays `active`; at `d` and `d + 1` days, variant transitions to `dormant` (hidden from unpinned `prepare_task`, never deleted), while `repo-x`'s `SkillPin` stays pinned to that exact `SkillRef` (with `pinned_variant_dormant` code, never shifted to active `owner_default`).
  - Owner restore (`restore_dormant_variant`) requires owner CLI authority, returns variant to `active` with refreshed activity timestamp, and leaves all `SkillPin`s and `owner_defaults` untouched.

## 7. TDD RED, Gates & Behavioral Mutation Receipts

- **Initial RED (stubbed `FixturePromotionStore` baseline):** `37 failed, 2 passed` on `tests/integration/test_sp4_skill_promotion.py` (`NotImplementedError("stub baseline")` across all promotion/merge/default/dormant assertions).
- **GREEN & Architecture Gates (Python 3.14.3 & Python 3.11.9):**
  - `uv sync --frozen --offline`: synced cleanly.
  - `.venv\Scripts\ruff.exe check src tests scripts`: `All checks passed!`
  - `.venv\Scripts\mypy.exe src tests scripts`: `Success: no issues found in 569 source files`
  - `.venv\Scripts\lint-imports.exe`: `Analyzed 276 files, 1874 dependencies. Contracts: 2 kept, 0 broken.`
  - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py` (Python 3.14.3): `48 passed`.
  - Isolated Python 3.11.9 (`venv311` with `PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `48 passed`.
- **Isolated Behavioral Mutations (all killed in temp copy at target assertions):**
  1. `partial_commit_on_epoch_fail` (commit item 1 before checking item 2) -> KILLED by `test_batch_approval_rejects_changed_epoch_or_resource` (`AssertionError: skills table changed unexpectedly`).
  2. `leak_repo_x_evidence_to_repo_y` (omit `ev.repo_id != repo_id`) -> KILLED by `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` (`Failed: DID NOT RAISE BrainError`).
  3. `leak_repo_x_evidence_after_promotion` (leak source evidence to `repo-y` only when skill is `OWNER`) -> KILLED by `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` (post-promotion `read_evidence` check).
  4. `shift_repo_pin_on_default_change` (rewrite matching pins in `apply_default_switch`) -> KILLED by `test_default_switch_threshold_boundary_read_ack_only` (`[0-5]`, `[0-3]`, `[1-5]`, `[1-3]`).
  5. `count_served_only_as_read_ack` (count `ServedReceipt`-only as `ReadAck`) -> KILLED by `test_default_switch_threshold_boundary_read_ack_only` (`n-1` false eligibility).
  6. `drop_project_content_check` (skip `check_project_content`) -> KILLED by `test_atomic_whole_batch_refusal_matrix` (`project_content_*`).
  7. `shift_pin_when_variant_goes_dormant` (delete pin on dormant transition) -> KILLED by `test_dormant_idle_threshold_and_restore_without_shifting_pins`.

## 8. Review Lens Self-Check (All 11 Lenses)

| Lens | Status | Application in SP4-4 Fixture Pack |
|---|---|---|
| 1. Crash between two durable steps | `holds` (fixture scope) | `commit_batch_promotion` validates every item/manifest/approval precondition before mutating any state; `partial_commit_on_epoch_fail` mutation kills confirm zero partial commit. Full SQLite two-store crash recovery remains in scope of SP3+SP4 production implementation. |
| 2. Restore, rollback and migration rewind state | `holds` | `test_batch_approval_rejects_changed_epoch_or_resource` tests post-restore `revision_epoch` bump with identical `skill_id`, `revision`, and `digest` (§20 case 96); `policy_locked` and `trust_generation` invalidation also covered. |
| 3. Old binaries, old data, version fences | `holds` | `CanonicalPromotionManifest.schema_version` rejects unknown versions (`schema_version=99` -> `UNSUPPORTED_VERSION`) before any mutation. |
| 4. Every path to the same invariant | `holds` | Scope, pin, and quarantine invariants checked across `prepare_task`, `search_knowledge`, `get_artifact` (both `delivery` and `explicit`), `read_evidence` (pre- and post-promotion), `promotion_queue`, `commit_batch_promotion`, `propose_variant_merge`, `sweep_dormant_variants`, and `restore_dormant_variant`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture store is single-threaded in-memory (no daemon threads/sockets); optimistic concurrency (`expected_owner_head_ref`, head revision, single-use nonce) is modeled and verified. |
| 6. Authority, identity and scope | `holds` | Every approval signs canonical `ApprovalMessage` over `manifest_digest()` / `proposal_digest()`, `store_id`, `owner_id`, `trust_generation`, `action`, `resource_digests`, `risk_level`, `nonce`, and `expires_at` via Ed25519; policy, signer revocation, repo grants, and project-content are re-checked live at commit time. |
| 7. Fail closed at limits and on the unknown | `holds` | Unknown `schema_version`, empty/duplicate batch, `policy_locked`, expired/replayed/untrusted approval, `n-1` below threshold, missing `ReadAck`, non-UTF-8 resources, and cross-owner/cross-repo refs all fail closed. |
| 8. What actually left, and to whom | `holds` | Promoted skills shared across `owner-dan` repos expose only skill resources & scope metadata; `EvidenceRecord` IDs/bytes, source repo identifiers (`repo-x`), absolute paths, and secrets are blocked from `repo-y` and cross-owner readers before and after promotion. |
| 9. The world outside the daemon | `holds` | Local file loads (`local_file`) never count toward `default` `ReadAck` thresholds or reset `dormant` idle days; real `ReviewApplyService` + `assert_not_skill_or_internal_target` reject Q25 harness skill-dir proposals pre-approval with `0` disk writes. |
| 10. Evidence and oracles | `holds` | Paired positive twins (`test_promotion_keeps_source_evidence_private_and_repo_pin_stable`, `n`/`n+1` thresholds, valid `Delivery` + `explicit` reads) alongside negative refusal matrices; RED observed and 7 isolated behavioral mutants killed at target assertions. |
| 11. The document agrees with itself | `holds` | Every dataset ID, manifest field tag (`spec_locked` vs `pending_§19`), test name, threshold (`5` / `2` / `3` / `90`), command output, and mutant result in this note matches `sp4_promotion_fixtures.py` and `test_sp4_skill_promotion.py`. |
