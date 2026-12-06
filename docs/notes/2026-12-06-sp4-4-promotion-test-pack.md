# SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope)

**Date:** 2026-12-06 · **Baseline:** `33f017f` · **Scope:** **`fixture`** (`SP4_PROMOTION_SCOPE = "fixture"`)

## 1. Explicit Scope Notice (`fixture` vs `native`)

- **Scope:** Strictly **`fixture`** only (`tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py`).
- SP3 skill storage tables (`SkillVersion`, `SkillPin`, `SkillUsage`, `ReadAck`, `SkillRef` with `revision_epoch`) and SP4-4 production `application/skill_promotion.py` do not exist yet on baseline `33f017f`.
- **Requirement sources in this checkout:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`, `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`, and `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md` (note: the SP4 implementation plan file is external to this `33f017f` checkout).
- **Reusability & `PromotionBackendProtocol` boundary:** `PromotionBackendProtocol` defines the core transaction/read contract (`capture_state`, `issue_nonce`, `commit_batch_promotion`, `prepare_task`, `get_artifact`, `read_evidence`) shared by `CanonicalPromotionManifest`, `build_batch_promotion_manifest`, `build_promotion_approval_message`, `assert_promotion_state_unchanged`, and `assert_batch_promotion_transition`. Queue/discovery/variant-lifecycle APIs (`promotion_queue`, `search_knowledge`, `create_delivery`, `propose_variant_merge`, `approve_variant_merge`, `record_usage`, `evaluate_default_switch`, `apply_default_switch`, `sweep_dormant_variants`, `restore_dormant_variant`) and test setup/fault-injection seams (`register_repo`, `add_skill`, `set_pin`, `set_default_threshold_config`, `quarantine_digest`, `skills`, `consumed_nonces`, `merge_proposals`, `restore_epoch`, `policy_locked`) are currently concrete methods/attributes on `FixturePromotionStore` and will bind to real SP3+SP4 port adapters once SP3 lands. Note that `capture_state(repo_principals=...)` probes `read_evidence` directly through the backend contract instead of deriving ACL booleans from internal dictionaries, snapshots store authority/policy/threshold/ack-ledger/sequence state, and only tolerates expected ACL errors (`NOT_FOUND`, `QUARANTINED`), propagating unexpected faults such as `POLICY_UNAVAILABLE` or `STORAGE_CORRUPT`.
- **§8.7 path regex tradeoff (`pending_§19` heuristic):** `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE` share Unicode/accented segment matching (`[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+`) and optional trailing `/` (`/?`), flagging single-component, dotted numeric (`/2026`, `/2026.1`), multi-segment trailing-slash directory (`/builds/cache/`, `/team/données/`), Unicode (`/données`, `/team/données/file.md`, `/dự-án/notes`), and Markdown inline backtick (`` `/build-cache` ``, `` `/2026.1` ``, `` `/données` ``, `` `/team/données/` ``, `` `/builds/cache/` ``) root-prefixed tokens while allowing clean relative paths (`docs/runbook.md`, `notes/checklist.md`, `builds/cache/`, `notes/données/`, `notes/données/résumé.md`), versions (`v2.1`), and ratios (`1/2.5`). Because `_ABS_POSIX_ROOT_RE` scans root-prefixed tokens conservatively, slash-command prose such as `` `/plan` `` or `" /plan"` also fails closed inside fixture scope; narrowing non-filesystem slash prose belongs to SP4-4/§19 confirmation.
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
| `project_heads` for promoted heads | `(owner-dan, repo-x, grp-*, var-*-main)` present | Cleared on promotion so unpinned `repo-x` later follows `owner_defaults` & `owner_heads` updates |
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
| `envelope.risk_level` | `spec_locked` | §11.3 server-classified risk (`RiskLevel.LOW` for plain-text `c6` component per `_kernel_approval.py`, matching §11.3:1150) |
| `envelope.risk_policy_version`, `envelope.subject_revision` | `spec_locked` | §11.3 `RISK_POLICY_VERSION` fence and `ApprovalMessage.subject_revision` equality (`sorted` by `ResourceDigest.name` across wire round-trips) |
| `envelope.trust_generation`, `nonce`, `expires_at` | `spec_locked` | §11.3 server-issued `IssuedNonce` binding, `issued_at <= now < expires_at`, single-use replay fence |
| `schema_version` (`1`) | **`pending_§19`** | SP4-0 note §3 #5 proposed canonical manifest version |
| `source_repo_id` | **`pending_§19`** | SP4-0 note §3 #5 proposed single-origin repo binding per batch |
| `items` canonical sort order | **`pending_§19`** | Deterministic sort by `SkillRef.sort_key()` (item tuple itself is `spec_locked`) |
| `items[].expected_owner_head_ref` | **`pending_§19`** | SP4-0 note §3 #5 proposed optimistic concurrency precondition on owner head |

## 5. Atomic Whole-Batch Refusal Matrix

Every case signs a server-issued approval for 2 skills (`skill-alpha` v2 + `skill-beta` v1), mutates **one** condition, invokes `commit_batch_promotion`, asserts BOTH the exact `ErrorCode` AND exact reason substring, and asserts `assert_promotion_state_unchanged(before, after)` (including `skills` with resource `executable`/`command_reference` flags, `parent_refs`/`evidence_ids`, `reuse_read_ack_count`, & `source_label`, `evidences`, `revoked_evidence_ids`, `project_heads`, `owner_heads`, `owner_defaults`, `repo_pins`, `variant_activity`, `issued_nonces`, `consumed_nonces`, `quarantined_digests`, `merge_proposals`, `usage_events`, `deliveries`, `issued_served_receipts`, `dormancy_refreshed_receipts`, `repo_policies`, `grants`, `registered_principals`, `checkout_ids`, `signers`, `trust_generation`, `restore_epoch`, `policy_locked`, `default_threshold_config`, `consumed_project_ack_receipts`, `consumed_project_ack_ids`, `authenticated_usage_indices`, `delivery_seq`, `receipt_seq`, and evidence ACLs):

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

- **Wire Canonical Round-Trip & Signer Key Pinning:**
  - `test_approval_wire_roundtrip_across_batch_merge_and_default_switch`: verifies `ApprovalMessage.from_dict(msg.to_dict())` (which sorts `resource_digests` by `d.name`) commits cleanly on batch promotion, variant merge, and default switch; verifies reordered canonical-equivalent `ApprovalMessage` (`reversed(resource_digests)` with identical `canonical_bytes()`) succeeds cleanly; and verifies exact `resource_digests` key-set equality with collision-free synthetic prefixes (`item:{idx}:res:{res.name}`, `merged:res:{res.name}`, `candidate:res:{res.name}`) across ALL reserved subject keys (`manifest`, `item:0:skill_ref`, `item:1:skill_ref`, `merge_proposal`, `source_a_ref`, `source_b_ref`, `merged_skill`, `proposal`, `candidate_ref`, `current_default_ref`).
  - `test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`: verifies `verify_enrolled_signer_signature` and `_expected_signer_key_digest` parse `SignerRecord.public_key`, enforce strict SK-vs-non-SK `ApprovalChannel` pairing, verify `SignerRecord.key_digest`, and verify the Ed25519 signature against the enrolled public key (zero private keys stored in `self.signers`) across batch promotion, variant merge, and default switch.
- **Unpinned Source Repo, `promotion_queue` Reuse Updates & Deterministic Ranking (`test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`, `test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id`, `test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`):**
  - Verifies `commit_batch_promotion` clears stale `project_heads` so unpinned `repo-x` receives subsequent `owner_defaults` switches and `owner_heads` advances, while pinned `grp-alpha` stays exact on `alpha_v1`.
  - Proves `record_usage` increments `reuse_read_ack_count` 1-to-1 strictly on verified in-repo successful `SkillScope.PROJECT` head `ReadAck`s (blocking `has_read_ack=False`, `task_succeeded=False`, wrong principal, duplicate `served_receipt_id` / `read_ack_id`, cross-repo, and non-head reads while isolating `OWNER` scope from `PROJECT` queues) and `promotion_queue` orders highest `reuse_read_ack_count` ahead of insertion and lexical `skill_id` order (`skill-zeta-high` outranking `skill-alpha-low`) with deterministic tie-breakers (`skill_id`, `revision_epoch`, `revision`).
- **Variant Merge Authority, Pre-Checks & Target Collision Protection:**
  - `test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion`: requires operator CLI `principal`, diffs against **both** `var-a` and `var-b`, binds full source refs + `merged_ref_digest` + `closure_resource_digests`, and inherits `var_a.lineage | var_b.lineage` (including `provider_egress=False` taint from `repo-y`, §20 case 97).
  - `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`: `propose_variant_merge` refuses colliding `new_variant_id` across `var-a` (`owner_default`), `var-b`, `var-c`, `var-proj`, and `new_skill_id`; concurrent pending proposals targeting `var-race` commit the first and refuse the second (`merge_target_variant_already_exists`).
  - `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined` (10 parameterized cases): enforces operator CLI authority and `OWNER`/`ACTIVE`/head/non-quarantined/non-restricted-lineage eligibility *as well as* merged-output quarantine checks (`merged_resources`, `merged_ref_digest`) via shared `_check_merged_output_quarantined` *before* computing diffs or storing `merge_proposals`.
  - `test_approve_variant_merge_refuses_stale_quarantined_or_unsigned` (16 parameterized cases): checks live `owner_heads`, closure/bytes integrity (`merged_closure_mismatch`), live `executable`/`command_reference` on `merged_resources`, quarantine on newly added merged resource digest and `merged_ref_digest`, source quarantine, post-proposal live `project-content` identifier failures in `examples.md`, single-use `pending_review`, signature/signer, server nonce/binding, `exact_expiry_instant`, `risk_policy_version`, and `subject_revision`.
- **Quarantine Scope, Delivery Nomination & Precedence (`test_quarantine_blocks_across_all_scopes_and_pins`, `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs`):**
  - Quarantining component digests or `SkillRef.digest` redacts explicit and pre-existing `delivery_id` reads and excludes from `prepare_task`, `search_knowledge`, and `promotion_queue`.
  - `create_delivery` enforces §8.8 `prepare_task` nomination: non-empty `skill_refs`, repo-visible (`NOT_FOUND` on cross-repo private `PROJECT` refs), and legitimately nominated (`skill_ref_not_nominated` for non-default `OWNER` variants, superseded revisions, overridden pinned groups, or unpinned `DORMANT` variants).
  - Delivery retries (`get_artifact(..., delivery_id=...)`) enforce quarantine precedence (`redacted`) and live `_candidate_for_group(..., include_dormant_pinned=True)` eligibility (`no_longer_eligible` when pin moved, superseded by newer head, or unpinned variant swept `DORMANT`), plus `(principal_id, repo_id, task_id, nominated SkillRef)` bindings (`NOT_FOUND` on mismatch).
- **Full §8.7 Project-Content Gate Sweep:**
  - `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (22 parameterized snippets inside `checklist.md` & `examples.md`, asserting `assert_promotion_state_unchanged`) + `test_project_content_gate_allows_clean_relative_paths` (`docs/runbook.md`, `notes/checklist.md`, `builds/cache/`, `notes/données/`, `notes/données/résumé.md`, `v2.1`, `ratio 1/2.5`) + `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` (`/2026.1`, `/données`, `` `/build-cache` ``, `` `/2026.1` ``, `` `/données` ``) + `test_project_content_gate_rejects_forbidden_resource_filenames` (`repo-x.md`, `mac-x.md`, `chk-late-fn.md` across batch, merge, default switch) + `test_default_switch_rejects_accompanying_resource_forbidden_identifier` cover `mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1`, single-component `/build-cache`, numeric `/2026`, dotted numeric `/2026.1`, backticked `` `/build-cache` `` / `` `/2026` `` / `` `/2026.1` `` / `` `/données` `` / `` `/team/données/` `` / `` `/builds/cache/` ``, Unicode `/données`, `/team/données/file.md`, `/team/données/`, `/builds/cache/`, `/dự-án/notes`, and multi-segment paths (`/root/...`, `/data/...`, `/workspace/...`, `/app/...`).
- **Q25 Harness Skill Directory Pre-Approval Ban (`test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`):**
  - Positive twin (`checkout / "CLAUDE.md"`) succeeds (`1` pending proposal), while real `assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal` reject checkout-relative and home-relative harness skill paths with `ErrorCode.UNSAFE_PATH` and `0` files on disk.
- **Parameterized `default` Evidence Boundaries (`pending_§19` defaults: `min_read_acks=5`, `min_distinct_repos=2` / `min_distinct_tasks_single_repo=3`, `require_non_inferior_success_rate=True`):**
  - `test_default_switch_threshold_boundary_read_ack_only` (`threshold_n in [5, 3]`, `offset in [-1, 0, 1]`): counts only deduplicated `mcp_delivery` events backed by unique server-issued `ServedReceiptRecord` receipts from `get_artifact(..., read_mode="delivery")` (`status="ok"`) on exact head `SkillRef` with authenticated caller `principal`, unique `read_ack_id`, and non-empty `task_id` (candidate deliveries sent to pinned consumer repos `repo-cand-1` / `repo-cand-2` while `repo-x` stays pinned on `var-a` and `repo-y` remains genuinely unpinned until `apply_default_switch` switches it to `var-b`).
  - `test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` verifies distinct per-read server-issued `ServedReceiptRecord` minting even on the same `delivery_id`, unshadowed wrong-`task_id` rejection on a fresh unused receipt, non-regression when stale `rcpt_1` replays after newer `dlv_2` (`mid_t2`), and retroactive immunity prior to `get_artifact`.
  - `test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` verifies `record_usage` authenticates `SkillUsageEvent.principal_id` and caller `principal` (`wrong`, `None`, missing caller, or spoofed caller fail cleanly without consuming the receipt) and advances `variant_activity` strictly by server `rcpt.served_at` (rejecting backdated `observed_at < served_at` and ignoring forward-claimed `observed_at = t0 + 89d`).
  - `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` enforces strict positive integer bounds (`< 1` or `bool` -> `INVALID_INPUT`) on `DefaultThresholdConfig` / `DormantThresholdConfig`, refuses weak caller configs (`threshold_below_store_policy`) in `evaluate_default_switch`, and refuses signed proposals when live `default_threshold_config` tightens before commit (`REVISION_CONFLICT`, `threshold_policy_changed`).
  - `test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy` verifies refused Delivery reads (`no_longer_eligible`, `redacted`) return `served_receipt_id=None`, and refused/synthetic/unissued `delivery_id` usage events neither update `variant_activity`/`reuse_read_ack_count` in `record_usage` nor count during `evaluate_default_switch` (`ignored_served_only`).
  - `test_default_switch_proposal_derives_rates_from_signed_counts_and_handles_zero_samples` verifies `candidate_success_rate` and `default_success_rate` are derived `@property`s on `DefaultSwitchProposal` (impossible to store untrusted float rates out of sync with signed integer counts, returning `0.0` cleanly on `total_count == 0`).
  - `test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success` verifies reused `read_ack_id`, reused `served_receipt_id`, and whitespace/empty `task_id` (`u-empty-task`) deduplicate/reject cleanly.
  - `test_default_switch_isolates_acks_and_rates_to_exact_head_ref` verifies surviving `OWNER/ACTIVE` older revisions never donate `ReadAck`s or success-rate failures to `owner_head`, and `evaluate_default_switch` blocks scripted candidates.
  - `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` (20 parameterized cases): asserts exact `(ErrorCode, reason)`, `assert_promotion_state_unchanged`, and stable `repo-x` pin across stale state, resource/skill-digest quarantine, post-proposal `executable`/`command_reference` mutations, challenge-envelope failures, and live attested-count drift (`candidate_evidence_drifted_still_eligible`, `default_evidence_drifted_still_eligible`, `default_failure_only_drifted_still_eligible` -> `default_switch_evidence_drifted`) even while `live_eval.eligible` remains `True`.
- **Parameterized `dormant` Idle Boundaries, Multi-Revision Dormancy & Refusal Nonce Preservation:**
  - `test_dormant_idle_threshold_and_restore_without_shifting_pins` (`idle_days_threshold in [90, 30]`, `offset in [-1, 0, 1]`), `test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` (verifies `sweep_dormant_variants` and `restore_dormant_variant` transition **all** `SkillScope.OWNER` revisions `(v1..vN)` of `(o, g, v)`, stop serving pre-sweep Deliveries on unpinned `repo-y` for both head and older dormant revisions via `no_longer_eligible` while keeping pinned `repo-x` Deliveries working with `pinned_variant_dormant` warnings on `prepare_task`, allow historical explicit reads, restore both revisions without shifting `repo-x` pin, and re-enable original pre-restore Delivery `dlv_y_rev2` on restored active head while keeping superseded `dlv_y_rev1` `no_longer_eligible`), `test_dormant_pin_isolated_from_active_default_and_unauthorized_restore_rejected`, `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, and `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`.

## 7. TDD RED, Gates & Traceable Behavioral Mutation Receipts

- **Initial RED (stubbed `FixturePromotionStore` baseline):**
  - Command: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_skill_promotion.py`
  - Result: `37 failed, 2 passed` (`NotImplementedError("stub baseline")`).
- **Stage-2 Round-5 RED (commit `c61c23b` fixture + Round-5 `F1`–`F6` test overlay before Round-5 fixture fixes):**
  - Command: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_skill_promotion.py`
  - Result: `11 failed, 122 passed in 2.09s` (`F1` receipt reuse/retroactive usage, `F2` pre-sweep unpinned dormant Delivery, `F3` `/2026.1` / `/données` / `/dự-án/notes` regexes, `F4` mismatched signer `public_key`/`key_digest`, `F5` stored float field mutability, `F6` missing `deliveries` snapshot check).
- **Stage-2 Round-6 RED (commit `bb1fa98` fixture + Round-6 `F1`–`F6` & `M1`–`M4` test additions before fixture fixes):**
  - Baseline `bb1fa98` + Round-6 failing test suite command: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_skill_promotion.py`
  - Observed Result: **`11 failed, 130 passed in 2.70s`**, failing on exact pinned node IDs:
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync /team/donn\xc3\xa9es/ dir.\n-absolute_path]` (`F5`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync `/team/donn\xc3\xa9es/` dir.\n-absolute_path]` (`F5`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache /builds/cache/ tmp.\n-absolute_path]` (`F5`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache `/builds/cache/` tmp.\n-absolute_path]` (`F5`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` (`M3`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`F6`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops` (`M2`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs` (`F1`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` (`F2`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_promotion_queue_tracks_verified_project_read_acks_via_record_usage` (`F3`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` (`F4`)
- **Traceable Config & Verified Artifact SHA-256 Digests (`F7` / §20 case 15):**
  - `pyproject.toml`: `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0`
  - `tests/support/sp4_promotion_fixtures.py`: `sha256:ebc5835db467161eb04d6b13de12852345c215c972a5160d80324eb6d14d2284`
  - `tests/integration/test_sp4_skill_promotion.py`: `sha256:be4a9379d0d367d34c3b4f0c997d751bf3932e754a1d4f0e38a7faf316d8bfbd`
  - External mutation harness (`<scratch>/run_mutations.py`): `sha256:f6ef1bfb63dd90540138a212c8672c491b1335fa3a4d890de0a464ffb948f8eb` (`62` mutants; verified upfront unique `old` match count `== 1` against `sp4_promotion_fixtures.py` and executed inside isolated temp copies under `PYTHONPATH=<tmp_case>;<ws>/src` via `.venv\Scripts\python.exe -m pytest -q --import-mode=importlib -p no:cacheprovider -k <test_filter> <tmp_case>/tests/integration/test_sp4_skill_promotion.py`).
- **GREEN & Architecture Gates (post-final-edit):**
  - `uv sync --frozen --offline` -> exit `0`
  - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!` (exit `0`)
  - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 569 source files` (exit `0`)
  - `.venv\Scripts\lint-imports.exe` -> `Analyzed 276 files, 1874 dependencies. Contracts: 2 kept, 0 broken.` (exit `0`)
  - Python 3.14.3 run (`.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `150 passed` (`141` in `tests/integration/test_sp4_skill_promotion.py` + `9` in `tests/architecture/test_imports.py`).
  - Isolated Python 3.11.9 run (`PYTHONPATH=<ws>\src;<ws>` + `<venv311>\Scripts\python.exe -m pytest -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `150 passed`.
- **Isolated Behavioral Mutations (62/62 killed in isolated temp copies via `.venv\Scripts\python.exe <scratch>/run_mutations.py`):**
  1. `partial_commit_on_epoch_fail` -> KILLED (`test_batch_approval_rejects_changed_epoch_or_resource`, `AssertionError: skills table changed unexpectedly`).
  2. `leak_repo_x_evidence_to_repo_y` -> KILLED (`test_promotion_keeps_source_evidence_private_and_repo_pin_stable`, `Failed: DID NOT RAISE BrainError`).
  3. `leak_repo_x_evidence_after_promotion` -> KILLED (`test_promotion_keeps_source_evidence_private_and_repo_pin_stable`, `AssertionError` in `assert_batch_promotion_transition`).
  4. `shift_repo_pin_on_default_change` -> KILLED (`test_default_switch_threshold_boundary_read_ack_only`, 4/6 cases fail).
  5. `count_served_only_as_read_ack` -> KILLED (`test_default_switch_threshold_boundary_read_ack_only`, 6/6 cases fail).
  6. `drop_project_content_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix`, 5 `project_content_*` cases fail).
  7. `shift_pin_when_variant_goes_dormant` -> KILLED (`test_dormant_idle_threshold_and_restore_without_shifting_pins`, 4/6 cases fail).
  8. `drop_signer_revoked_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[signer_revoked]`).
  9. `drop_wrong_owner_item_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[wrong_owner_item]`).
  10. `drop_status_active_guard` -> KILLED (`test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]`, `AssertionError`).
  11. `drop_default_changed_guard_on_default_switch` -> KILLED (`test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[default_changed]`).
  12. `drop_source_head_guard_on_merge_approve` -> KILLED (`test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[source_variant_advanced]`).
  13. `accept_exact_expiry_instant` -> KILLED (`test_atomic_whole_batch_refusal_matrix[exact_expiry_instant]`).
  14. `drop_issued_nonce_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[unissued_nonce]`).
  15. `drop_risk_policy_version_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[risk_policy_version_mismatch]`).
  16. `drop_manifest_store_id_check` -> KILLED (`test_atomic_whole_batch_refusal_matrix[manifest_store_id_mismatch]`, `AssertionError`).
  17. `consume_nonce_before_batch_validation` -> KILLED (`test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`, `AssertionError`).
  18. `drop_read_ack_head_ref_check` -> KILLED (`test_default_switch_isolates_acks_and_rates_to_exact_head_ref`, `AssertionError: assert 5 == 0`).
  19. `drop_merge_target_unused_check` -> KILLED (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`).
  20. `drop_skill_digest_quarantine_check` -> KILLED (`test_quarantine_blocks_across_all_scopes_and_pins`, `AssertionError`).
  21. `drop_merge_output_exec_and_quarantine_check` -> KILLED (`test_approve_variant_merge_refuses_stale_quarantined_or_unsigned`).
  22. `drop_machine_id_from_forbidden_idents` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[...mac-x...]`, `Failed: DID NOT RAISE BrainError`).
  23. `drop_delivery_task_id_check` -> KILLED (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `Failed: DID NOT RAISE BrainError`).
  24. `reject_unsorted_wire_approval` -> KILLED (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `BrainError: revision_conflict: approval_resource_closure_or_risk_mismatch`).
  25. `keep_stale_project_head_after_promotion` -> KILLED (`test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`, `AssertionError`).
  26. `skip_merge_propose_precheck` -> KILLED (`test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`, 8/10 cases fail).
  27. `stale_pin_beats_quarantine_on_delivery` -> KILLED (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `AssertionError`).
  28. `drop_single_component_root_path_regex` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`).
  29. `drop_resource_filename_content_check` -> KILLED (`test_project_content_gate_rejects_forbidden_resource_filenames`).
  30. `drop_read_ack_id_uniqueness_check` -> KILLED (`test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success`, `AssertionError: assert 2 == 1`).
  31. `drop_default_switch_script_metadata_check` -> KILLED (`test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, `AssertionError`).
  32. `drop_delivery_principal_check` -> KILLED (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`).
  33. `drop_delivery_repo_check` -> KILLED (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`).
  34. `allow_refused_or_synthetic_delivery_usage` -> KILLED (`test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy`, `AssertionError: assert 6 == 0`).
  35. `drop_merge_propose_output_quarantine_check` -> KILLED (`test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`).
  36. `drop_default_switch_evidence_drift_check` -> KILLED (`test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`).
  37. `drop_backtick_and_numeric_path_regex` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`).
  38. `drop_unicode_and_dotted_numeric_path_regex` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`).
  39. `mark_only_head_dormant` -> KILLED (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `AssertionError`).
  40. `swallow_unexpected_acl_errors` -> KILLED (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `Failed: DID NOT RAISE BrainError`).
  41. `drop_ack_task_required` -> KILLED (`test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success`, `AssertionError: assert 2 == 1`).
  42. `collide_resource_digest_keys_with_skill_ref` -> KILLED (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `BrainError: invalid_input: duplicate resource digest name`).
  43. `collide_merge_and_default_resource_digest_keys` -> KILLED (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `BrainError: invalid_input: duplicate resource digest name`).
  44. `collide_default_switch_resource_digest_keys` -> KILLED (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `BrainError: invalid_input: duplicate resource digest name`).
  45. `drop_receipt_binding_and_retroactive_check` -> KILLED (`test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events`, `AssertionError: assert 1 == 0`).
  46. `allow_receipt_dormancy_replay` -> KILLED (`test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events`, `AssertionError: variant_activity == mid_t2` regressed to `mid_t`).
  47. `serve_dormant_preexisting_delivery_unpinned` -> KILLED (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `AssertionError: 'ok' != 'no_longer_eligible'`).
  48. `drop_signer_key_digest_check` -> KILLED (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `Failed: DID NOT RAISE BrainError`).
  49. `drop_signer_enrolled_pubkey_verify` -> KILLED (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `Failed: DID NOT RAISE BrainError`).
  50. `drop_deliveries_and_receipts_snapshot_check` -> KILLED (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `AssertionError: Regex 'deliveries changed unexpectedly'`).
  51. `drop_promotion_queue_reuse_sort` -> KILLED (`test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id`, `AssertionError: ('skill-alpha-low', 1, 1, 1) != ('skill-zeta-high', 1, 1, 9)`).
  52. `drop_create_delivery_nomination_check` -> KILLED (`test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs`, `Failed: DID NOT RAISE BrainError`).
  53. `drop_usage_principal_check` -> KILLED (`test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy`, `AssertionError: assert 1 == 0`).
  54. `use_caller_observed_at_for_dormancy` -> KILLED (`test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy`, `AssertionError: 2027-03-05 != store.now`).
  55. `drop_project_reuse_ack_increment` -> KILLED (`test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`, `AssertionError: ('skill-alpha-live', 0) != ('skill-zeta-live', 6)`).
  56. `drop_threshold_config_positive_bounds` -> KILLED (`test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `Failed: DID NOT RAISE BrainError`).
  57. `drop_evaluate_and_apply_live_threshold_policy_check` -> KILLED (`test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `AssertionError: assert True is False`).
  58. `drop_apply_live_threshold_policy_check` -> KILLED (`test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `AssertionError: 'threshold_policy_changed'` vs `'threshold_no_longer_met:read_ack_count_below_threshold'`).
  59. `drop_multi_segment_trailing_slash_regex` -> KILLED (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, 4/22 trailing-slash cases fail).
  60. `drop_authority_and_seq_snapshot_check` -> KILLED (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `Failed: DID NOT RAISE AssertionError`).
  61. `drop_signer_sk_channel_pair_check` -> KILLED (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `Failed: DID NOT RAISE BrainError`).
  62. `allow_superseded_delivery_retry_post_restore` -> KILLED (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `AssertionError: 'ok' != 'no_longer_eligible'`).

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
   7. Fail closed at limits/unknown: `holds` (missing evidence yields `ACLOutcome` `"not_found"` only on `NOT_FOUND`).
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
   1. Crash between durable steps: `not applicable` (documentation path metadata change only).
   2. Restore, rollback, migration: `not applicable` (documentation path metadata change only).
   3. Old binaries/data, version fences: `not applicable` (documentation path metadata change only).
   4. Every path to same invariant: `not applicable` (documentation path metadata change only).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation path metadata change only).
   6. Authority, identity, scope: `not applicable` (documentation path metadata change only).
   7. Fail closed at limits/unknown: `not applicable` (documentation path metadata change only).
   8. What actually left and to whom: `not applicable` (documentation path metadata change only).
   9. World outside daemon: `not applicable` (documentation path metadata change only).
   10. Evidence and oracles: `not applicable` (documentation path metadata change only).
   11. Document agrees with itself: `fixed here` (explicit note that SP4 plan is external to `33f017f`).

---

### Stage-2 Round-2 Fix Notes (`@codex-reviewer` `#16`: F1–F8, M1–M2)

#### Stage-2 Round-2 F1 (Lens 3, 5, 6: Server-issued challenge binding, strict expiry, policy version & store fences)
1. **Invariant:** Every approval must match a live, unspent, server-issued challenge for the exact store, policy version, and subject before its expiry instant.
2. **Sibling sweep:** Checked `FixturePromotionStore.issue_nonce` (added here storing `(issued, issued_at)`), `_verify_signed_approval` (enforces `RISK_POLICY_VERSION`, `expected_subject_revision`, `issued_nonces` existence & metadata match, `issued_at <= now < expires_at`), `commit_batch_promotion` (`manifest.store_id == self.store_id`), `approve_variant_merge` & `apply_default_switch` (delegate to `_verify_signed_approval`), test helpers, and `MANIFEST_FIELD_TAGS`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (challenge checks precede state writes and `consumed_nonces` mutations).
   2. Restore, rollback, migration: `holds` (`trust_generation` bound in `IssuedNonce` & `ApprovalMessage`).
   3. Old binaries/data, version fences: `fixed here` (`RISK_POLICY_VERSION` and `subject_revision` checked).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch enforce identical rules).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`now >= expires_at` & `now < issued_at` fail closed).
   6. Authority, identity, scope: `fixed here` (`manifest.store_id`, `approval.store_id`, `nonce_binding_mismatch` fail closed).
   7. Fail closed at limits/unknown: `fixed here` (unissued nonce -> `UNAUTHENTICATED`).
   8. What actually left and to whom: `holds` (rejected approvals release no promoted/merged skills or nonces).
   9. World outside daemon: `not applicable` (in-memory challenge table aligned to `src/superbrain/storage/_policy_approvals.py`).
   10. Evidence and oracles: `fixed here` (F1 matrix rows across batch/merge/default + 4 mutants killed).
   11. Document agrees with itself: `fixed here` (§4, §5, §6, §7 updated).

#### Stage-2 Round-2 F2 (Lens 2, 6, 10: Exact `head_ref` attribution for default-switch `ReadAck`s & rates)
1. **Invariant:** Default-switch `ReadAck` evidence and success rates must be attributed strictly to the exact candidate and incumbent `SkillRef`s bound in the proposal/approval, never to older surviving revisions of the same variant.
2. **Sibling sweep:** Checked `_valid_read_ack_events` (`ev.skill_ref == head_ref`), `evaluate_default_switch` (`cand_head_ref` & `current_default_ref`, `distinct_tasks = len({(ev.repo_id, ev.task_id) ...})`), `apply_default_switch` (`cand_head_ref` & `live_default_ref` live check), and `sweep_dormant_variants` (already checks only `owner_heads` — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (read-only evaluation; commit happens in `apply_default_switch`).
   2. Restore, rollback, migration: `fixed here` (surviving pre-restore & same-epoch `OWNER/ACTIVE` older revisions never donate ReadAcks or incumbent failures).
   3. Old binaries/data, version fences: `holds` (4-tuple `SkillRef` includes `revision_epoch` & `revision`).
   4. Every path to same invariant: `holds` (candidate and incumbent both flow through `_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `holds` (`candidate_head_or_epoch_changed` & `current_default_head_changed` reject drift).
   6. Authority, identity, scope: `holds` (active `OWNER` head required).
   7. Fail closed at limits/unknown: `holds` (`0` ReadAcks fails closed).
   8. What actually left and to whom: `holds` (repo pins remain unchanged).
   9. World outside daemon: `not applicable` (in-memory usage ledger).
   10. Evidence and oracles: `fixed here` (`test_default_switch_isolates_acks_and_rates_to_exact_head_ref` + `drop_read_ack_head_ref_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F3 (Lens 4, 6: Merge target variant & skill ID uniqueness)
1. **Invariant:** A variant merge must create a distinct new variant and must never overwrite an existing variant head or silently change the effective owner default without a separate default-switch approval.
2. **Sibling sweep:** Checked `_ensure_merge_target_unused` (`owner_defaults`, `owner_heads`, `project_heads`, `skills` variant + `skill_id`), `propose_variant_merge`, `approve_variant_merge`, `commit_batch_promotion` (rejects `OWNER` items), and `apply_default_switch` (separate signed flow).
3. **Lens table:**
   1. Crash between durable steps: `holds` (checks precede state writes).
   2. Restore, rollback, migration: `holds` (scans persisted `skills` across epochs).
   3. Old binaries/data, version fences: `holds` (checks existing `new_skill_id` revisions).
   4. Every path to same invariant: `fixed here` (checked at both propose and approve).
   5. Concurrency, shutdown, cutoffs: `fixed here` (concurrent pending proposals serialize cleanly; second refuses).
   6. Authority, identity, scope: `fixed here` (`var-a`, `var-b`, `owner_default`, `var-c`, `var-proj` protected).
   7. Fail closed at limits/unknown: `holds` (`REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (`owner_defaults` & `repo_pins` unchanged).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals` + `drop_merge_target_unused_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F4 (Lens 4, 7, 10: Quarantine on `SkillRef.digest` & component resources)
1. **Invariant:** Quarantining either a skill revision's own `SkillRef.digest` or any component resource digest must block promotion, queue nomination, search, and serving across all scopes and pins.
2. **Sibling sweep:** Replaced `_has_quarantined_resource` with `_is_quarantined`; verified `promotion_queue`, `_candidate_for_group`, `search_knowledge`, `get_artifact`, `_validate_promotion_item`, `approve_variant_merge`, `_valid_read_ack_events`, `evaluate_default_switch`, and `apply_default_switch`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (quarantine check precedes commit).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` persists across epochs).
   3. Old binaries/data, version fences: `not applicable` (SHA-256 content hashes).
   4. Every path to same invariant: `fixed here` (all read/search/queue/commit/default paths).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-quarantine `delivery_id` reads `redacted` post-quarantine).
   6. Authority, identity, scope: `holds` (`PROJECT` and `OWNER`, pinned and unpinned without fallback).
   7. Fail closed at limits/unknown: `fixed here` (component and `SkillRef` digests block completely).
   8. What actually left and to whom: `holds` (`resources == {}` on `redacted`).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (`gamma_v1.ref.digest` in queue, `alpha_v2.ref.digest` delivery/explicit, `beta_v1.ref.digest` batch, `var_b.ref.digest` default + `drop_skill_digest_quarantine_check` killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 Round-2 F5 (Lens 4, 6, 7: Live re-validation of merged output closure in `approve_variant_merge`)
1. **Invariant:** Merge approval must re-validate the live merged output closure at commit time—including resource quarantine, skill-digest quarantine, closure integrity, and non-executable/non-command metadata—not only the source variants.
2. **Sibling sweep:** Checked `propose_variant_merge`, `approve_variant_merge` (rechecks `executable`/`command_reference`, `compute_skill_closure_digests`, `merged_ref_digest`, quarantine on output skill & resources, lineage union, live `check_project_content`), `_validate_promotion_item`, and `apply_default_switch`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede writes).
   2. Restore, rollback, migration: `holds` (live `quarantined_digests` & registry checked at commit).
   3. Old binaries/data, version fences: `holds` (closure & ref digests bound in signed approval).
   4. Every path to same invariant: `fixed here` (source and output both checked live).
   5. Concurrency, shutdown, cutoffs: `holds` (post-proposal escalation & quarantine caught).
   6. Authority, identity, scope: `fixed here` (`executable`/`command_reference` blocked `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (`INTEGRITY_FAILURE` / `QUARANTINED` / `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (quarantined/forbidden outputs never ship).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (5 merge refusal cases + `drop_merge_output_exec_and_quarantine_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F6 (Lens 4, 8: §8.7 project-content identifiers, arbitrary root paths, & L2 files)
1. **Invariant:** The owner-scope project-content gate must reject all §8.7 forbidden classes—absolute paths, repo names, machine names, and internal IDs—across every resource in the skill closure.
2. **Sibling sweep:** Expanded `_forbidden_identifiers` (`repo_id`, `store_id`, `checkout_ids`, `evidence_id`, `principal_id`, `machine_id`); updated `check_project_content`, `register_repo`, `build_repo_xy_batch_dataset`; verified batch promotion, merge proposal/approval, and default switch.
3. **Lens table:**
   1. Crash between durable steps: `holds` (checks precede writes).
   2. Restore, rollback, migration: `holds` (scans live owner registry).
   3. Old binaries/data, version fences: `holds` (applies uniformly across closures).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous scan).
   6. Authority, identity, scope: `holds` (`owner` scope leak fence).
   7. Fail closed at limits/unknown: `fixed here` (`/root/...`, `/data/...`, `/workspace/...`, `/app/...` fail closed).
   8. What actually left and to whom: `fixed here` (`mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1` inside `checklist.md`/`examples.md` blocked).
   9. World outside daemon: `not applicable` (pattern + native `PrivacyFilter`).
   10. Evidence and oracles: `fixed here` (L2 sweep + default-switch F6 test + `drop_machine_id_from_forbidden_idents` killed).
   11. Document agrees with itself: `fixed here` (§2, §5, §6, §7 updated).

#### Stage-2 Round-2 F7 (Lens 4, 6, 10: Delivery `task_id` binding, §20 case 99)
1. **Invariant:** A delivery-mode read must verify the requesting `task_id` matches the delivery's bound `task_id` alongside `principal`, `repo_id`, and nominated `SkillRef`, returning `NOT_FOUND` on mismatch.
2. **Sibling sweep:** Added `task_id: str | None = None` to `PromotionBackendProtocol.get_artifact` and `FixturePromotionStore.get_artifact`, checked `create_delivery`, updated all `get_artifact(..., delivery_id=...)` calls in tests.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (exact `SkillRef` still required).
   3. Old binaries/data, version fences: `not applicable` (protocol & store updated together).
   4. Every path to same invariant: `fixed here` (`PromotionBackendProtocol` & `FixturePromotionStore`).
   5. Concurrency, shutdown, cutoffs: `holds` (concurrent deliveries isolated per `(delivery_id, task_id)`).
   6. Authority, identity, scope: `fixed here` (wrong/omitted `task_id` fails closed `NOT_FOUND`).
   7. Fail closed at limits/unknown: `fixed here` (`delivery_id` without `task_id` returns `NOT_FOUND`).
   8. What actually left and to whom: `holds` (`0` bytes on mismatch).
   9. World outside daemon: `not applicable` (in-memory delivery table).
   10. Evidence and oracles: `fixed here` (`drop_delivery_task_id_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F8 (Lens 1, 10: Complete refusal-state oracle & unconsumed nonce preservation)
1. **Invariant:** Every refused mutation must preserve all mutating state—including `consumed_nonces`, `project_heads`, `variant_activity`, and `quarantined_digests`—and the test oracle must assert complete state preservation.
2. **Sibling sweep:** Updated `PromotionStateSnapshot`, `capture_state`, `assert_promotion_state_unchanged`, `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, and added `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`.
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (complete state tuple asserted unchanged on refusal).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` & `project_heads` covered).
   3. Old binaries/data, version fences: `holds` (`schema_version` & `risk_policy_version` refusals preserve full snapshot).
   4. Every path to same invariant: `fixed here` (batch, merge, racing merge, default switch, F6 & retry refusals).
   5. Concurrency, shutdown, cutoffs: `holds` (expiry refusals leave nonce unconsumed).
   6. Authority, identity, scope: `holds` (failed auth preserves activity & nonces).
   7. Fail closed at limits/unknown: `holds` (0 partial mutations).
   8. What actually left and to whom: `holds` (ACLs probed alongside store dicts).
   9. World outside daemon: `not applicable` (in-memory oracle).
   10. Evidence and oracles: `fixed here` (`test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry` + `consume_nonce_before_batch_validation` killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 Round-2 M1 (Lens 10: Exact returned bytes check on positive `get_artifact`)
1. **Invariant:** Positive `get_artifact` assertions must verify the exact expected closure filename-to-bytes mapping rather than only `status == "ok"` and absence of secret substrings.
2. **Sibling sweep:** Checked `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` and `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` (both assert exact `{r.name: r.content for r in rec.resources}`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read assertion).
   2. Restore, rollback, migration: `not applicable` (read assertion).
   3. Old binaries/data, version fences: `not applicable` (read assertion).
   4. Every path to same invariant: `fixed here` (explicit owner read and delivery read both assert full bytes).
   5. Concurrency, shutdown, cutoffs: `not applicable` (read assertion).
   6. Authority, identity, scope: `holds` (unauthorized/unpromoted still raise `NOT_FOUND`).
   7. Fail closed at limits/unknown: `holds` (redacted/ineligible still return `{}`).
   8. What actually left and to whom: `holds` (positive closure bytes verified free of private evidence).
   9. World outside daemon: `not applicable` (in-memory read result).
   10. Evidence and oracles: `fixed here` (empty `{}` or altered bytes fail exact dict equality).
   11. Document agrees with itself: `fixed here` (§3 updated).

#### Stage-2 Round-2 M2 (Lens 11 / `AGENTS.md`: Complete 3-part fix notes for every finding)
1. **Invariant:** Every review finding—Major, Important, or Minor—must be documented with a complete 3-part fix note (`Invariant`, `Sibling sweep`, and 11-row `Lens table` covering any newly introduced test or code surface).
2. **Sibling sweep:** Checked Stage-1 M1–M4 and Stage-2 Round-2 F1–F8, M1–M2 in §8.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation remediation).
   2. Restore, rollback, migration: `not applicable` (documentation remediation).
   3. Old binaries/data, version fences: `not applicable` (documentation remediation).
   4. Every path to same invariant: `not applicable` (documentation remediation).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation remediation).
   6. Authority, identity, scope: `not applicable` (documentation remediation).
   7. Fail closed at limits/unknown: `not applicable` (documentation remediation).
   8. What actually left and to whom: `not applicable` (documentation remediation).
   9. World outside daemon: `not applicable` (documentation remediation).
   10. Evidence and oracles: `not applicable` (documentation remediation).
   11. Document agrees with itself: `fixed here` (explicit 11-row tables & matching counts).

---

### Stage-2 Round-3 Fix Notes (`@codex-reviewer` `#26`: F1–F9, M1–M3)

#### Stage-2 Round-3 F1 (Lens 3, 6, 10: Wire round-trip approval canonical ordering)
1. **Invariant:** Approval verification must yield the identical result for any `ApprovalMessage` having identical canonical signed bytes, including after `to_dict()` / `from_dict()` serialization.
2. **Sibling sweep:** Checked `build_promotion_approval_message`, `build_variant_merge_approval_message`, `build_default_switch_approval_message` (fixed here: emit `resource_digests` sorted by `d.name` matching `ApprovalMessage.to_dict()`), `_verify_signed_approval` (fixed here: compares `sorted(approval.resource_digests, key=lambda d: d.name)` against `sorted(expected_resource_digests, key=lambda d: d.name)`), `sign_approval_message` / `verify_ed25519_signature` (already use `message.canonical_bytes()` — holds), and `ApprovalMessage` in `_kernel_approval.py` (unowned/already canonical — holds). Added `test_approval_wire_roundtrip_across_batch_merge_and_default_switch`.
3. **Lens table (builders, `_verify_signed_approval`, and round-trip tests):**
   1. Crash between durable steps: `holds` (no change to write ordering).
   2. Restore, rollback, migration: `holds` (persisted/serialized `ApprovalMessage` JSON round-trips across restarts).
   3. Old binaries/data, version fences: `fixed here` (sorted wire envelopes and insertion-ordered constructors agree on canonical bytes).
   4. Every path to same invariant: `fixed here` (batch promotion, variant merge, and default switch builders + verifier all canonicalize `resource_digests` by `d.name`).
   5. Concurrency, shutdown, cutoffs: `holds` (nonce and expiry semantics unchanged across wire round-trip).
   6. Authority, identity, scope: `holds` (Ed25519 signature verifies `canonical_bytes()`, still binding every `(name, digest)` pair).
   7. Fail closed at limits/unknown: `holds` (added/removed/modified `(name, digest)` entry still fails closed with `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (same ACL & leak gates apply post-verification).
   9. World outside daemon: `not applicable` (wire-JSON serialization invariant in Python).
   10. Evidence and oracles: `fixed here` (round-trip positive tests on all 3 paths + reversed-tuple canonical-equivalent test + `reject_unsorted_wire_approval` mutant killed).
   11. Document agrees with itself: `fixed here` (§4 & §6 updated).

#### Stage-2 Round-3 F2 (Lens 4, 6: Clear stale `project_heads` upon promotion & check `rec.scope is SkillScope.PROJECT`)
1. **Invariant:** Once a skill revision is promoted to `owner` scope, its former `project` head must not outrank `owner_defaults` for unpinned source-repo lookups (§8.8).
2. **Sibling sweep:** Checked `commit_batch_promotion` (fixed here: deletes matching `(owner_id, source_repo_id, group_id, variant_id)` from `self.project_heads`), `_candidate_for_group` (fixed here: requires `rec.scope is SkillScope.PROJECT` on `project_heads` lookup before falling through to `owner_defaults`), `promotion_queue` (already checks `rec.scope is SkillScope.PROJECT` — holds), `prepare_task` (calls `_candidate_for_group` — holds), `search_knowledge` (lists all visible active skills independently of `project_heads` — holds), and `approve_variant_merge` (`set_project_head=False` — holds). Added `test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`.
3. **Lens table (`commit_batch_promotion`, `_candidate_for_group`, and unpinned source-repo tests):**
   1. Crash between durable steps: `holds` (`project_heads` cleanup executes inside the atomic commit block after all validations pass).
   2. Restore, rollback, migration: `holds` (`owner_heads` and `owner_defaults` become authoritative for unpinned lookups across epochs).
   3. Old binaries/data, version fences: `holds` (defensive `rec.scope is SkillScope.PROJECT` check in `_candidate_for_group` handles any pre-existing stale entries too).
   4. Every path to same invariant: `fixed here` (`commit_batch_promotion` cleanup + `_candidate_for_group` guard + `promotion_queue` already scoped).
   5. Concurrency, shutdown, cutoffs: `holds` (subsequent `owner_heads` advances from `repo-y` propagate to unpinned `repo-x`).
   6. Authority, identity, scope: `fixed here` (pinned `grp-alpha` stays on `alpha_v1` while unpinned `grp-beta` respects `owner_defaults` switches).
   7. Fail closed at limits/unknown: `holds` (if owner default is absent/quarantined, returns `None`).
   8. What actually left and to whom: `holds` (evidence stays private to `repo-x`).
   9. World outside daemon: `not applicable` (in-memory store candidate resolution).
   10. Evidence and oracles: `fixed here` (`test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates` + `keep_stale_project_head_after_promotion` mutant killed).
   11. Document agrees with itself: `fixed here` (§3 & §6 updated).

#### Stage-2 Round-3 F3 (Lens 4, 6, 8: `propose_variant_merge` caller authority & source eligibility before diff/storage)
1. **Invariant:** `propose_variant_merge` must authorize the caller and validate source `OWNER`/`ACTIVE`/head/quarantine/lineage eligibility *before* computing diffs or storing a pending merge proposal containing source bytes (§8.7–§8.8, case 86).
2. **Sibling sweep:** Checked `propose_variant_merge` and `approve_variant_merge`: extracted shared `_validate_merge_sources` helper requiring `scope is OWNER`, `status is ACTIVE`, live `owner_heads`, non-quarantined sources, and non-restricted lineage; added required `principal: Principal` parameter enforced via `self._require_operator(principal, owner_id)` BEFORE reading/diffing source bytes; checked all 8 test callers plus new `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`. Checked `commit_batch_promotion` & `apply_default_switch` (both already call `_require_operator` upfront — holds).
3. **Lens table (`propose_variant_merge`, `_validate_merge_sources`, pre-check tests):**
   1. Crash between durable steps: `holds` (all validations run before `_render_resource_diff` and `self.merge_proposals[proposal_id] = ...`).
   2. Restore, rollback, migration: `holds` (checks live `owner_heads` across `restore_epoch`).
   3. Old binaries/data, version fences: `holds` (`VariantMergeProposal` format unchanged).
   4. Every path to same invariant: `fixed here` (`propose_variant_merge` and `approve_variant_merge` share `_validate_merge_sources`).
   5. Concurrency, shutdown, cutoffs: `holds` (stale non-head sources rejected at proposal time too).
   6. Authority, identity, scope: `fixed here` (`_require_operator` blocks non-CLI and cross-owner callers; `PROJECT` and `PENDING_APPROVAL` rejected).
   7. Fail closed at limits/unknown: `fixed here` (unauthorized, wrong scope/status, stale head, quarantined, and restricted lineage fail before diff creation).
   8. What actually left and to whom: `fixed here` (0 source bytes copied into `diff_vs_a`/`diff_vs_b` or `merge_proposals` on refusal).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (8 parameterized refusal cases + `skip_merge_propose_precheck` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-2 Round-3 F4 (Lens 4, 7, 10: Quarantine must beat `no_longer_eligible` on Delivery retry)
1. **Invariant:** After verifying Delivery authorization (`principal`, `repo_id`, `task_id`, `skill_ref`), a quarantined revision must always return `status="redacted"` with `{}` resources even if the repo's pin subsequently changed (§20 cases 86, 100).
2. **Sibling sweep:** Checked `FixturePromotionStore.get_artifact` (fixed here: moved `if self._is_quarantined(rec): return ReadSkillResult(status="redacted", ...)` right after delivery binding verification and BEFORE `cur_pin != skill_ref` `no_longer_eligible` check), `_candidate_for_group` (`_is_quarantined` already checked for pinned candidates — holds), `search_knowledge` (checks `_is_quarantined` — holds), and `promotion_queue` (checks `_is_quarantined` — holds).
3. **Lens table (`get_artifact` and Delivery stale+quarantined tests):**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (quarantine set persists across pin shifts and epochs).
   3. Old binaries/data, version fences: `not applicable` (digest-based quarantine).
   4. Every path to same invariant: `fixed here` (explicit, live delivery, and stale-pin delivery all return `redacted` on quarantine).
   5. Concurrency, shutdown, cutoffs: `holds` (race where pin shifts and item is quarantined resolves to `redacted`).
   6. Authority, identity, scope: `holds` (delivery auth `principal`/`repo`/`task`/`skill_ref` still runs first, returning `NOT_FOUND` to unauthorized callers).
   7. Fail closed at limits/unknown: `fixed here` (`redacted` takes precedence over `no_longer_eligible` for both component and `SkillRef` digests).
   8. What actually left and to whom: `holds` (`resources == {}` on both `redacted` and `no_longer_eligible`).
   9. World outside daemon: `not applicable` (in-memory delivery read).
   10. Evidence and oracles: `fixed here` (verified stale+quarantined via both component digest and `SkillRef.digest` + `stale_pin_beats_quarantine_on_delivery` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-2 Round-3 F5 (Lens 4, 8, 10: §8.7 single-component POSIX paths & resource filenames)
1. **Invariant:** The owner-scope project-content gate must reject §8.7 absolute paths (including single-component paths like `/build-cache`) and project-specific identifiers in both resource *names* and *bodies* across all resources.
2. **Sibling sweep:** Updated `_ABS_POSIX_ROOT_RE` in `sp4_promotion_fixtures.py` to match single-component POSIX root paths (e.g. `/build-cache`, `/secrets`, `/tmp`) with boundary guards so inline ratios (`a/b`), URLs (`https://...`), and XML closing tags (`</private>`) remain unaffected; extracted `_scan_text_for_paths_and_idents` invoked on BOTH `res.name` and decoded `res.content`, and passed `resource_names` + `resources` to `PrivacyFilter().apply(...)` in `check_project_content`; checked all callers (`_validate_promotion_item`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` — all use `check_project_content` — holds). Added `/build-cache` case and `test_project_content_gate_rejects_forbidden_resource_filenames`.
3. **Lens table (`_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `check_project_content`, F5 tests):**
   1. Crash between durable steps: `holds` (checks run before writes).
   2. Restore, rollback, migration: `holds` (scans live owner registry on commit).
   3. Old binaries/data, version fences: `holds` (applies uniformly to all resource tuples).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, and default switch share `check_project_content`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous scan).
   6. Authority, identity, scope: `holds` (`owner` scope leak gate).
   7. Fail closed at limits/unknown: `fixed here` (arbitrary single-component `/<name>` POSIX paths fail closed).
   8. What actually left and to whom: `fixed here` (both filenames like `repo-x.md` / `mac-x.md` / `chk-late-fn.md` and bodies with `/build-cache` blocked before entering `owner` scope).
   9. World outside daemon: `not applicable` (string/bytes pattern + native `PrivacyFilter`).
   10. Evidence and oracles: `fixed here` (`drop_single_component_root_path_regex` with `r"(?!x)x"` and `drop_resource_filename_content_check` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F6 (Lens 6, 10: Independent uniqueness of `served_receipt_id`, `read_ack_id`, & non-empty `task_id`)
1. **Invariant:** Each counted `ReadAck` for default-switch evaluation must bind to a distinct `(served_receipt_id, read_ack_id, task_id)` for the exact `SkillRef` rather than deduplicating only by `served_receipt_id`.
2. **Sibling sweep:** Checked `_valid_read_ack_events` in `sp4_promotion_fixtures.py` (fixed here: requires non-empty `ev.task_id` and tracks both `seen_receipts` and `seen_acks`, preventing double-counting when either `served_receipt_id` or `read_ack_id` is reused); checked `evaluate_default_switch` (`distinct_tasks = len({(ev.repo_id, ev.task_id)})` — holds) and `apply_default_switch` (calls live `evaluate_default_switch` — holds). Updated `test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success` to verify `read_ack_id` reuse with distinct `served_receipt_id`s and vice-versa.
3. **Lens table (`_valid_read_ack_events` and duplicate-ID tests):**
   1. Crash between durable steps: `holds` (read-only tally).
   2. Restore, rollback, migration: `holds` (exact `SkillRef` epoch check still enforced).
   3. Old binaries/data, version fences: `holds` (`SkillUsageEvent` compatibility kept).
   4. Every path to same invariant: `fixed here` (candidate and incumbent tallying share `_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `holds` (duplicate receipts/acks from retries never inflate evidence counts).
   6. Authority, identity, scope: `fixed here` (requires `mcp_delivery`, non-empty `task_id`, unique `served_receipt_id`, unique `read_ack_id`).
   7. Fail closed at limits/unknown: `fixed here` (empty `task_id` or reused ack/receipt ID excluded).
   8. What actually left and to whom: `holds` (pins unchanged).
   9. World outside daemon: `not applicable` (in-memory event list).
   10. Evidence and oracles: `fixed here` (tested both `read_ack_id` reuse & `served_receipt_id` reuse + `drop_read_ack_id_uniqueness_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F7 (Lens 4, 6, 7: Default-switch blocks `executable`/`command_reference` metadata)
1. **Invariant:** `evaluate_default_switch` and `apply_default_switch` must reject any candidate closure containing `executable=True` or `command_reference=True` resources under `SKILL_PROMOTE`, because resource digests do not cover those flags (§8.6, §11.3).
2. **Sibling sweep:** Checked `_validate_promotion_item` (`commit_batch_promotion` — already checks `r.executable or r.command_reference` — holds), `propose_variant_merge` & `approve_variant_merge` (already check — holds), `evaluate_default_switch` (fixed here: returns `_fail("unactivated_scripted_resource")` when `any(r.executable or r.command_reference for r in cand_rec.resources)`), and `apply_default_switch` (fixed here: raises `BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")` before closure/digest checks).
3. **Lens table (`evaluate_default_switch`, `apply_default_switch`, and F7 matrix rows):**
   1. Crash between durable steps: `holds` (check runs before `consumed_nonces` and `owner_defaults` mutation).
   2. Restore, rollback, migration: `holds` (live candidate record inspected post-proposal).
   3. Old binaries/data, version fences: `holds` (covers metadata fields unhashed by `digest_bytes`).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, evaluate default switch, and apply default switch all block unactivated script metadata).
   5. Concurrency, shutdown, cutoffs: `holds` (post-proposal flag escalation rejected at apply time).
   6. Authority, identity, scope: `fixed here` (`SKILL_PROMOTE` default switch refuses unactivated executable/command flags with `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (both flags fail closed).
   8. What actually left and to whom: `holds` (`owner_defaults` and `repo_pins` unchanged).
   9. World outside daemon: `not applicable` (no scripts written/executed).
   10. Evidence and oracles: `fixed here` (tested `evaluate_default_switch` + `candidate_executable_mutated` & `candidate_command_ref_mutated` in `apply_default_switch` + `drop_default_switch_script_metadata_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F8 (Lens 1, 10: Snapshot completeness, error propagation, & F6 state assertions)
1. **Invariant:** `capture_state` and refusal tests must capture all mutable skill/usage metadata (including resource `executable`/`command_reference` flags, `parent_refs`, `evidence_ids`, and `usage_events`), propagate unexpected `read_evidence` errors, and verify unchanged state on every refusal test.
2. **Sibling sweep:** Checked `SkillStateRow` (added `resources`, `parent_refs`, `evidence_ids`), `PromotionStateSnapshot` & `assert_promotion_state_unchanged` (added `usage_events`), `capture_state` (propagates non-`NOT_FOUND`/non-`QUARANTINED` `BrainError`s instead of masking as `"not_found"`), `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (fixed here: asserts `assert_promotion_state_unchanged` on both batch and merge), and all other refusal matrices (`test_batch_approval_rejects_changed_epoch_or_resource`, `test_atomic_whole_batch_refusal_matrix`, `test_variant_merge_refuses_...`, `test_propose_variant_merge_refuses_...`, `test_approve_variant_merge_refuses_...`, `test_apply_default_switch_refuses_...`, `test_project_content_gate_rejects_forbidden_resource_filenames`, `test_default_switch_rejects_accompanying_resource_forbidden_identifier`, `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry` — all verified calling `assert_promotion_state_unchanged`).
3. **Lens table (`SkillStateRow`, `PromotionStateSnapshot`, `capture_state`, refusal test suites):**
   1. Crash between durable steps: `fixed here` (`usage_events`, `resources` flags, `parent_refs`, `evidence_ids` now asserted unchanged on every refusal).
   2. Restore, rollback, migration: `holds` (snapshot compares full cross-epoch records).
   3. Old binaries/data, version fences: `holds` (captures complete state across schema-guarded store).
   4. Every path to same invariant: `fixed here` (every refusal suite now asserts `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `holds` (partial/uncommitted usage or nonce records detected immediately).
   6. Authority, identity, scope: `fixed here` (unexpected ACL `BrainError`s like `IDENTITY_MISMATCH` now propagate instead of collapsing to `"not_found"`).
   7. Fail closed at limits/unknown: `fixed here` (unexpected errors fail fast).
   8. What actually left and to whom: `holds` (ACLs probed alongside complete store snapshot).
   9. World outside daemon: `not applicable` (in-memory snapshot).
   10. Evidence and oracles: `fixed here` (all refusal tests assert complete snapshot preservation).
   11. Document agrees with itself: `fixed here` (§5 & §6 updated).

#### Stage-2 Round-3 F9 (Lens 6, 10: Unshadowed `principal_id` & `repo_id` checks in Delivery test)
1. **Invariant:** Each Delivery binding check (`principal_id`, `repo_id`, `task_id`, `nominated SkillRef`) must fail independently at its own guard on an otherwise valid, visible, nominated ref (§20 case 99).
2. **Sibling sweep:** Checked `get_artifact` (verifies `d_principal`, `d_repo`, `task_id is not None and d_task == task_id`, `skill_ref in nominated`), `create_delivery`, and `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` (rewrote negative binding cases so `dlv_y` nominates `alpha_v2` on `(principal_y, repo_y, "task-deliv-y")`, registered `p_y_second` on `repo_y` and `repo-z` granted to `principal_y`, and mutated ONE binding field per call across `task_id`, `task_id=None`, `skill_ref`, `principal`, `repo_id`).
3. **Lens table (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` and delivery mutants):**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (nominated 4-tuple `SkillRef` binding).
   3. Old binaries/data, version fences: `not applicable` (fixture read protocol).
   4. Every path to same invariant: `fixed here` (each of `d_principal`, `d_repo`, `d_task`, `skill_ref in nominated` tested unshadowed).
   5. Concurrency, shutdown, cutoffs: `holds` (different tasks/principals/repos on same skill ref stay isolated).
   6. Authority, identity, scope: `fixed here` (wrong principal alone and wrong repo alone on visible nominated `OWNER` skill return `NOT_FOUND`).
   7. Fail closed at limits/unknown: `fixed here` (all 5 single-field mismatches fail closed `NOT_FOUND`).
   8. What actually left and to whom: `holds` (0 bytes returned).
   9. World outside daemon: `not applicable` (in-memory delivery table).
   10. Evidence and oracles: `fixed here` (`drop_delivery_task_id_check`, `drop_delivery_principal_check`, and `drop_delivery_repo_check` mutants all killed independently).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 M1 (Lens 11: `c6` `RiskLevel.LOW` & `envelope.subject_revision` alignment)
1. **Invariant:** Documented field classifications and expected risk levels must match the actual production constants, `_kernel_approval` classification rules, and `MANIFEST_FIELD_TAGS`.
2. **Sibling sweep:** Corrected §4 `envelope.risk_level` description to `RiskLevel.LOW` (matching `_kernel_approval.py:402,415` and §11.3:1150) and added `envelope.subject_revision` to `MANIFEST_FIELD_TAGS` in `sp4_promotion_fixtures.py` and `test_manifest_tags_spec_locked_and_pending_s19_fields`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (tag metadata & doc text).
   2. Restore, rollback, migration: `not applicable` (tag metadata & doc text).
   3. Old binaries/data, version fences: `fixed here` (`envelope.subject_revision` & `envelope.risk_policy_version` documented and tagged `spec_locked`).
   4. Every path to same invariant: `holds` (`build_*_approval_message` all use `classify_proposal_risk((RiskResource("c6"),))` -> `LOW`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (tag dictionary metadata and Markdown text only; no concurrent runtime path).
   6. Authority, identity, scope: `holds` (`ApprovalAction.SKILL_PROMOTE` still uses `SIGNER_CHANNELS` since `terminal_eligible=False`).
   7. Fail closed at limits/unknown: `holds` (`subject_revision != 1` fails closed).
   8. What actually left and to whom: `not applicable` (tag dictionary metadata and Markdown text only; no external disclosure payload).
   9. World outside daemon: `not applicable` (tag dictionary metadata and Markdown text only; no host filesystem/process state).
   10. Evidence and oracles: `fixed here` (`test_manifest_tags_spec_locked_and_pending_s19_fields` asserts `envelope.subject_revision`).
   11. Document agrees with itself: `fixed here` (§4 matches `MANIFEST_FIELD_TAGS` and `_kernel_approval.py`).

#### Stage-2 Round-3 M2 (Lens 10, 11: Accurate `PromotionBackendProtocol` reusability boundary)
1. **Invariant:** Documentation must state accurately which test assertions run through `PromotionBackendProtocol` versus concrete `FixturePromotionStore` methods and test-setup attributes.
2. **Sibling sweep:** Audited §1 of this note against `PromotionBackendProtocol` (`sp4_promotion_fixtures.py`) and test call sites (`test_sp4_skill_promotion.py`); updated §1 Reusability bullet cleanly without overclaiming protocol isolation for unlanded SP3+SP4 port surfaces.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (scope documentation).
   2. Restore, rollback, migration: `not applicable` (scope documentation).
   3. Old binaries/data, version fences: `not applicable` (scope documentation).
   4. Every path to same invariant: `holds` (protocol lists exact 6 implemented methods).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation scope description only; no lifecycle/concurrency execution).
   6. Authority, identity, scope: `holds` (`fixture` vs future SP3+SP4 scope cleanly separated).
   7. Fail closed at limits/unknown: `not applicable` (documentation scope description only; no input boundary parsing).
   8. What actually left and to whom: `not applicable` (documentation scope description only; no payload or disclosure boundary).
   9. World outside daemon: `not applicable` (documentation scope description only; no external process/filesystem resource).
   10. Evidence and oracles: `holds` (`capture_state`, `issue_nonce`, `commit_batch_promotion`, `prepare_task`, `get_artifact`, `read_evidence` match protocol).
   11. Document agrees with itself: `fixed here` (§1 matches `sp4_promotion_fixtures.py`).

#### Stage-2 Round-3 M3 (Lens 11 / `AGENTS.md`: Explicit 11-row Lens tables for every fix note)
1. **Invariant:** Every fix note in the repository's remediation documentation must include all 11 lenses on separate explicit rows rather than grouping ranges.
2. **Sibling sweep:** Checked every single fix note across Stage-1 (`F1`–`F4`, `M1`–`M4`), Stage-2 Round-2 (`F1`–`F8`, `M1`–`M2`), and Stage-2 Round-3 (`F1`–`F9`, `M1`–`M3`) in §8 of this note; replaced all grouped rows (`1–10`, `1–3`, `5–7`) with explicit rows `1` through `11`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (remediation table format).
   2. Restore, rollback, migration: `not applicable` (remediation table format).
   3. Old binaries/data, version fences: `not applicable` (remediation table format).
   4. Every path to same invariant: `not applicable` (remediation table format).
   5. Concurrency, shutdown, cutoffs: `not applicable` (remediation table format).
   6. Authority, identity, scope: `not applicable` (remediation table format).
   7. Fail closed at limits/unknown: `not applicable` (remediation table format).
   8. What actually left and to whom: `not applicable` (remediation table format).
   9. World outside daemon: `not applicable` (remediation table format).
   10. Evidence and oracles: `not applicable` (remediation table format).
   11. Document agrees with itself: `fixed here` (all 30 fix notes contain explicit 1..11 rows and match code/outputs).

### Stage-2 Round-4 Fix Notes (`@codex-reviewer` `#37` F1–F6, M1–M2 & `@reviewer` `#34` deferred minors)

#### Stage-2 Round-4 F1 (Lens 4, 7, 10: Delivery-read verification required for usage attribution & dormancy refresh)
1. **Invariant:** Usage attribution for `ReadAck` counting and `variant_activity` dormancy refresh must require an explicit verified non-refused `ok` Delivery read issued by `get_artifact(..., read_mode="delivery")`, never accepting refused (`no_longer_eligible` / `redacted`) or synthetic/unissued events.
2. **Sibling sweep:** Audited `get_artifact` (originally tracked successful delivery reads and refined in Round-5 to issue `ServedReceiptRecord`), `_is_verified_delivery_event`, `record_usage` (skips updating `variant_activity` and `reuse_read_ack_count` for unverified `mcp_delivery` events), `_valid_read_ack_events` & `evaluate_default_switch` (`ignored_served_only` ignores unverified usage), `create_delivery` / `prepare_task` (bind delivery metadata without granting read-ack eligibility until explicit Delivery `get_artifact` succeeds — holds), and test helpers (`_setup_default_group_with_evidence` / `_record_delivery_usage` switched onto genuine `create_delivery` -> `get_artifact` -> `record_usage` over unpinned `repo-z` + `repo-y`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory usage log only; verified read state is populated after read-eligibility/quarantine checks succeed and before returning `ok`).
   2. Restore, rollback, migration: `holds` (post-restore pin changes or quarantines invalidate subsequent Delivery `get_artifact` reads before any new delivery receipt is issued).
   3. Old binaries/data, version fences: `holds` (`ev.skill_ref` on delivery read verification includes full `(skill_id, revision_epoch, revision, digest)`).
   4. Every path to same invariant: `fixed here` (shared `_is_verified_delivery_event` gates both `record_usage` and `evaluate_default_switch`/`_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store; order is explicitly `create_delivery` -> `get_artifact` -> `record_usage`).
   6. Authority, identity, scope: `holds` (`get_artifact` enforces `principal_id`, `repo_id`, `task_id`, active scope/pin, and quarantine before recording delivery verification).
   7. Fail closed at limits/unknown: `fixed here` (refused reads and fabricated `delivery_id`/`has_served_receipt=True` events never update `variant_activity`/`reuse_read_ack_count` and are ignored as `ignored_served_only` on evaluation).
   8. What actually left and to whom: `holds` (`redacted` / `no_longer_eligible` reads return empty `resources={}` and never leave an ack token).
   9. World outside daemon: `not applicable` (in-memory delivery receipts without external RPC persistence).
   10. Evidence and oracles: `fixed here` (`test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy` + `allow_refused_or_synthetic_delivery_usage` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated for verified Delivery flow and `repo-z`).

#### Stage-2 Round-4 F2 (Lens 4, 6, 7: Quarantine checks on merged output digests before persisting `propose_variant_merge`)
1. **Invariant:** Proposed merged artifacts whose component digests or resulting `merged_ref_digest` are quarantined must be refused at proposal creation time *before* computing diffs or persisting `merge_proposals`, using the exact same quarantine oracle as merge approval.
2. **Sibling sweep:** Extracted `_check_merged_output_quarantined` shared between `propose_variant_merge` (fixed here, called prior to diffing or writing `merge_proposals`) and `approve_variant_merge` (checks live quarantine at approval time — holds); audited `commit_batch_promotion` (calls `_validate_promotion_item` before mutating — holds) and `apply_default_switch` (checks live quarantine on candidate — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (`_check_merged_output_quarantined` runs before writing to `self.merge_proposals`).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` survives store state and blocks both pre-existing and newly quarantined output digests).
   3. Old binaries/data, version fences: `holds` (digest check operates directly on SHA-256 `ResourceDigest` and `SkillRef.digest`).
   4. Every path to same invariant: `fixed here` (`propose_variant_merge` and `approve_variant_merge` share `_check_merged_output_quarantined`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store).
   6. Authority, identity, scope: `holds` (operator authority and source checks precede output quarantine check, refusing non-mutating before storing proposals).
   7. Fail closed at limits/unknown: `fixed here` (both quarantined merged component digests and quarantined `merged_ref_digest` fail closed with `(QUARANTINED, "merged_output_quarantined")` at propose and approve time).
   8. What actually left and to whom: `holds` (no diff output or `MergeProposal` leaks when output digest is quarantined).
   9. World outside daemon: `not applicable` (in-memory `quarantined_digests` set).
   10. Evidence and oracles: `fixed here` (added `merged_resources_quarantined` & `merged_ref_digest_quarantined` to `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined` + `drop_merge_propose_output_quarantine_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated to 10 cases and mutant #35).

#### Stage-2 Round-4 F3 (Lens 2, 4, 7, 10: Exact attested-count drift verification in `apply_default_switch`)
1. **Invariant:** An approved default-switch proposal must be refused if live attested counts or outcome statistics drift from the exact signed proposal values between approval signing and `apply_default_switch`, even when the candidate still satisfies threshold eligibility.
2. **Sibling sweep:** Audited `apply_default_switch` (fixed here: verifies all 7 attested count/diversity/outcome fields on `live_eval.proposal` against `proposal`), `commit_batch_promotion` (binds full `SkillRef`, `closure_resource_digests`, and `expected_owner_head_ref` — holds), and `approve_variant_merge` (binds full `owner_heads`, `merged_ref_digest`, `closure_resource_digests`, and live closure bytes — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (drift verification runs before consuming nonce or updating `owner_defaults`).
   2. Restore, rollback, migration: `fixed here` (evidence added/removed/re-evaluated post-signing fails closed with `REVISION_CONFLICT` even if `live_eval.eligible` stays `True`).
   3. Old binaries/data, version fences: `holds` (`DefaultSwitchProposal.approval_digest` already covers attested counts; live recheck prevents TOCTOU drift without changing schema).
   4. Every path to same invariant: `holds` (`apply_default_switch` is the single mutation entrypoint for `owner_defaults` switches).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; explicit TOCTOU simulation via post-signing usage events).
   6. Authority, identity, scope: `holds` (existing approval envelope binding and operator check remain intact).
   7. Fail closed at limits/unknown: `fixed here` (any mismatch across `valid_read_ack_count`, `distinct_repos`, `distinct_tasks`, `candidate_succeeded_count`, `candidate_total_count`, `default_succeeded_count`, or `default_total_count` raises `(REVISION_CONFLICT, "default_switch_evidence_drifted")`).
   8. What actually left and to whom: `not applicable` (owner-scope pointer metadata only; no cross-repo disclosure).
   9. World outside daemon: `not applicable` (in-memory usage events).
   10. Evidence and oracles: `fixed here` (`candidate_evidence_drifted_still_eligible` & `default_evidence_drifted_still_eligible` in `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` + `drop_default_switch_evidence_drift_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated to 19 cases and mutant #36).

#### Stage-2 Round-4 F4 (Lens 4, 7, 8, 10: Numeric and backtick POSIX root paths in §8.7 project-content gate + `/plan` tradeoff)
1. **Invariant:** The §8.7 `project-content` gate must scan the same path patterns uniformly across raw prose, Markdown inline backticks, and single-component numeric root paths while permitting clean relative paths.
2. **Sibling sweep:** Audited `_ABS_POSIX_ROOT_RE` in `sp4_promotion_fixtures.py` (fixed here: handles `(?<=[\s(\[\"'=,:`])` and `(?=$|[\s)\]}\"'.,;!?`])` plus numeric single components `(?!\d+\.\d+)(?:[A-Za-z0-9._-]+)`), `_scan_text_for_paths_and_idents` (reused identically by `_validate_project_content_gate` across `commit_batch_promotion`, `approve_variant_merge`, and `apply_default_switch`, plus resource filenames — holds), and `PrivacyFilter` redaction (unchanged — holds). Documented the `/plan` slash-command conservative fail-closed tradeoff in §1.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure read/validation predicate).
   2. Restore, rollback, migration: `not applicable` (stateless regex predicate).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope path scanner; final production §8.7 rules wait on SP4-4/§19).
   4. Every path to same invariant: `holds` (single `_ABS_POSIX_ROOT_RE` and `_validate_project_content_gate` used by batch promotion, merge approval, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure function over resource strings).
   6. Authority, identity, scope: `holds` (blocks un-sanitized root-relative or project-specific content before owner-scope publication).
   7. Fail closed at limits/unknown: `fixed here` (numeric single-component `/2026` and backtick-wrapped `` `/build-cache` `` / `` `/2026` `` fail closed while clean relative paths `docs/runbook.md` and `notes/checklist.md` pass).
   8. What actually left and to whom: `fixed here` (prevents project-specific paths wrapped in Markdown code spans from leaving `repo-x`).
   9. World outside daemon: `not applicable` (scans string payloads in memory, not host paths).
   10. Evidence and oracles: `fixed here` (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` 12 cases, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths`, and `drop_backtick_and_numeric_path_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1 tradeoff note, §6, and §7 updated).

#### Stage-2 Round-4 F5 (Lens 2, 4, 6, 10: Dormancy sweep & restore across all `OWNER` revisions of a variant)
1. **Invariant:** Marking a variant `DORMANT` or restoring it to `ACTIVE` must apply across **all** `SkillScope.OWNER` revisions of `(owner_id, group_id, variant_id)` so older revisions neither leak through unpinned search/delivery nor stay stranded `DORMANT` after restore.
2. **Sibling sweep:** Extracted `_variant_owner_records(owner_id, group_id, variant_id)`; updated both `sweep_dormant_variants` (transitions all `OWNER/ACTIVE` revisions of that variant) and `restore_dormant_variant` (transitions all `OWNER/DORMANT` revisions of that variant back to `ACTIVE` without modifying `SkillScope.PROJECT` revisions, `owner_defaults`, or `repo_pins`); checked `search_knowledge` & `prepare_task` (already check each record's `.status`, emitting `pinned_variant_dormant` on pinned revisions — holds) and `commit_batch_promotion` (only promotes `PROJECT` revisions — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory dict replacement after threshold check).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` restores all `OWNER/DORMANT` revisions `(v1..vN)` together without touching `owner_defaults` or `repo_pins`).
   3. Old binaries/data, version fences: `holds` (each revision keeps its own `SkillRef` epoch, revision, and digest).
   4. Every path to same invariant: `fixed here` (`sweep_dormant_variants` and `restore_dormant_variant` share `_variant_owner_records`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded sweep at explicit `now` timestamp).
   6. Authority, identity, scope: `fixed here` (`PROJECT` revisions remain untouched; unpinned repos stop receiving stale older `OWNER` revisions via `search_knowledge` / `prepare_task`; operator authority required on restore).
   7. Fail closed at limits/unknown: `holds` (`search_knowledge` & `prepare_task` filter/warn on `DORMANT` status per revision).
   8. What actually left and to whom: `holds` (no dormant `OWNER` revision resources served to unpinned repos; pinned repo receives `pinned_variant_dormant` warning only for its pinned ref).
   9. World outside daemon: `not applicable` (in-memory fixture store).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` + `mark_only_head_dormant` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-4 F6 (Lens 1, 7, 10: Complete `SkillEvidence` / `reuse_read_ack_count` / `source_label` snapshot & strict ACL error propagation)
1. **Invariant:** State-unchanged assertions must snapshot every persisted skill, evidence, and lineage field, and snapshot probes must propagate unexpected storage failures rather than silently mapping them to `not_found`.
2. **Sibling sweep:** Audited `SkillStateRow` (`added reuse_read_ack_count`, `source_label`), `PromotionStateSnapshot` (added `evidences` digest/lineage/scope snapshot and `revoked_evidence_ids`), `capture_state` (fixed here: snapshots `self.evidences`, `self.revoked_evidence_ids`, `rec.reuse_read_ack_count`, `rec.source_label`, and propagates unexpected `BrainError` codes outside `{QUARANTINED, NOT_FOUND}`), and `assert_promotion_state_unchanged` (added explicit checks on `evidences` and `revoked_evidence_ids`, plus second merge approval integration check in `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`).
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (atomicity helper now detects silent tampering of `evidences`, `revoked_evidence_ids`, `reuse_read_ack_count`, or `source_label` across any refused operation).
   2. Restore, rollback, migration: `holds` (revoked evidence and ACL state remain verifiable across snapshot comparisons).
   3. Old binaries/data, version fences: `not applicable` (test-oracle dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `holds` (all negative matrix and lifecycle tests use shared `capture_state` + `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous snapshot capture).
   6. Authority, identity, scope: `holds` (`capture_state` continues probing `read_evidence` per `(ev_id, repo_id)`).
   7. Fail closed at limits/unknown: `fixed here` (non-`{QUARANTINED, NOT_FOUND}` `BrainError`s such as `STORAGE_CORRUPT` propagate instead of masking as `not_found`).
   8. What actually left and to whom: `holds` (cross-repo `evidence_acl` invariant remains checked on every snapshot).
   9. World outside daemon: `not applicable` (in-memory store probe).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `swallow_unexpected_acl_errors` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §5, §6, and §7 updated).

#### Stage-2 Round-4 M1 (Lens 3, 4, 7: Collision-free synthetic resource digest key prefixes across all approval manifest builders)
1. **Invariant:** Synthetic resource digest names injected into `ApprovalMessage.resource_digests` must inhabit a disjoint namespace from reserved subject-binding keys (`skill_ref`, `merge_proposal`, `proposal`, `schema_version`, etc.).
2. **Sibling sweep:** Audited all 3 builders in `sp4_promotion_fixtures.py`: `build_promotion_approval_message` (`item:{idx}:res:{res.name}`), `build_variant_merge_approval_message` (`merged:res:{res.name}`), and `build_default_switch_approval_message` (`candidate:res:{res.name}`); checked `build_batch_promotion_manifest` (builds items before message — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure approval-message construction helper).
   2. Restore, rollback, migration: `not applicable` (pure approval-message construction helper).
   3. Old binaries/data, version fences: `fixed here` (disjoint `:res:` prefix prevents key shadowing even if a skill contains `skill_ref`, `merge_proposal`, or `proposal` as an accompanying resource filename).
   4. Every path to same invariant: `fixed here` (all 3 `build_*_approval_message` builders updated uniformly).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure deterministic builder).
   6. Authority, identity, scope: `holds` (wire round-trip preserves exact `canonical_bytes()` across sorted resource digests).
   7. Fail closed at limits/unknown: `holds` (distinct keys ensure subject digest binds without resource collision).
   8. What actually left and to whom: `not applicable` (digest name formatting only; digests still SHA-256 of bytes).
   9. World outside daemon: `not applicable` (in-memory construction).
   10. Evidence and oracles: `fixed here` (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch` exercises filenames `skill_ref`, `merge_proposal`, and `proposal` + `collide_resource_digest_keys_with_skill_ref` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-4 M2 (Lens 11 & `@reviewer` `#34` deferred minors: Reasoned `not applicable` rows + empty `task_id` & ACL error mutants)
1. **Invariant:** Every `not applicable` entry in review-lens tables must state its explicit reason, and all deferred minor assertions (`task_id` whitespace/empty check, ACL unexpected-error propagation, `/plan` regex tradeoff) must have pinned tests and mutation gates.
2. **Sibling sweep:** Audited every `not applicable` line in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` via `rg -n "not applicable"` and added explicit parenthetical reasons to the 7 remaining bare rows (`Stage-2 Round-3 M1` lines 5/8/9 and `Stage-2 Round-3 M2` lines 5/7/8/9); verified `u-empty-task` direct delivery case and `swallow_unexpected_acl_errors` / `drop_ack_task_required` mutants; documented `/plan` conservative tradeoff in §1.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation audit & test/mutant additions only).
   2. Restore, rollback, migration: `not applicable` (documentation audit & test/mutant additions only).
   3. Old binaries/data, version fences: `not applicable` (documentation audit & test/mutant additions only).
   4. Every path to same invariant: `holds` (`rg` confirms zero bare `not applicable` entries remain across all fix notes).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation audit & test/mutant additions only).
   6. Authority, identity, scope: `holds` (empty `task_id` remains blocked even with a server-issued delivery receipt present).
   7. Fail closed at limits/unknown: `fixed here` (empty/whitespace `task_id` and non-ACL `BrainError`s fail closed).
   8. What actually left and to whom: `not applicable` (documentation audit & test/mutant additions only).
   9. World outside daemon: `not applicable` (documentation audit & test/mutant additions only).
   10. Evidence and oracles: `fixed here` (`drop_ack_task_required` & `swallow_unexpected_acl_errors` mutants killed; `u-empty-task` verified).
   11. Document agrees with itself: `fixed here` (all 38 Stage-1..Round-4 fix notes updated cleanly and aligned with Round-5 notes below).

### Stage-2 Round-5 Fix Notes (`@codex-reviewer` `#51` F1–F7, M1–M2 & `@reviewer` `#47` failure-only drift)

#### Stage-2 Round-5 F1 (Lens 4, 6, 10: Server-issued 1-to-1 `ServedReceiptRecord` & temporal read ordering)
1. **Invariant:** Each counted `ReadAck` and dormancy refresh must be backed by a unique server-issued `ServedReceiptRecord` minted during an `ok` Delivery `get_artifact` read, usable at most once for `ReadAck`/`variant_activity` refresh and never retroactively matching usage events logged prior to that read.
2. **Sibling sweep:** Added `ServedReceiptRecord` & `ReadSkillResult.served_receipt_id`, replaced `verified_delivery_reads` with `issued_served_receipts` (`_receipt_seq`) and `dormancy_refreshed_receipts` in `FixturePromotionStore`, updated `_is_verified_delivery_event(ev, usage_idx)` (checking receipt existence, `(delivery_id, repo_id, task_id, skill_ref)` binding, and `usage_idx >= issued_after_usage_index`), `record_usage` (first-use `dormancy_refreshed_receipts` gate), `_valid_read_ack_events` (`enumerate` index + 1-to-1 `seen_receipts`/`seen_acks`), `evaluate_default_switch` (`enumerate` index for `ignored_served_only`), `_record_delivery_usage` (returns real `(dlv_id, actual_receipt_id)`), and `u-empty-task` (uses synthetic `ServedReceiptRecord`); checked `prepare_task` / `create_delivery` / explicit `get_artifact` (`served_receipt_id=None` on explicit & refused reads — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory store; `issued_served_receipts` and `ReadSkillResult.served_receipt_id` mint after all ACL/pin/dormancy/quarantine checks succeed).
   2. Restore, rollback, migration: `holds` (existing `issued_served_receipts` remain bound to exact `SkillRef` epoch/revision/digest).
   3. Old binaries/data, version fences: `holds` (`ServedReceiptRecord.skill_ref` carries full `(skill_id, revision_epoch, revision, digest)`).
   4. Every path to same invariant: `fixed here` (single `_is_verified_delivery_event(ev, usage_idx)` enforces receipt + temporal check across `record_usage`, `_valid_read_ack_events`, and `evaluate_default_switch`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture using monotonic `_receipt_seq` and `issued_after_usage_index`).
   6. Authority, identity, scope: `fixed here` (prevents one `delivery_id` from validating forged `served_receipt_id` strings, prevents receipt replay across tasks or dormancy timestamps, and blocks pre-read usage events).
   7. Fail closed at limits/unknown: `fixed here` (missing/unissued receipts, mismatched binding, pre-read `usage_idx < issued_after_usage_index`, and replayed receipts fail attribution cleanly).
   8. What actually left and to whom: `holds` (refused `redacted`/`no_longer_eligible` and explicit reads return `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory delivery receipts with no external RPC transport).
   10. Evidence and oracles: `fixed here` (`test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` + `drop_receipt_binding_and_retroactive_check` & `allow_receipt_dormancy_replay` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated with `ServedReceiptRecord` flow).

#### Stage-2 Round-5 F2 (Lens 4, 6, 8, 10: Pre-existing unpinned Delivery stops serving `DORMANT` variants)
1. **Invariant:** An unpinned `mcp_delivery` read must stop serving a variant (`status="no_longer_eligible"`, empty `resources={}`, `served_receipt_id=None`) once that variant sweeps to `DORMANT`, while pinned deliveries continue serving their exact pinned ref and historical explicit reads remain available.
2. **Sibling sweep:** Updated `get_artifact` Delivery branch to refuse `cur_pin is None and rec.status is not SkillStatus.ACTIVE` with `status="no_longer_eligible"` after quarantine check (`redacted` still beats `no_longer_eligible`); audited `prepare_task` (already filters unpinned `DORMANT` and emits `pinned_variant_dormant` on pinned ref — holds), `search_knowledge` (already skips `rec.status is not SkillStatus.ACTIVE` — holds), `sweep_dormant_variants` / `restore_dormant_variant` (updates all `OWNER` revisions via `_variant_owner_records` — holds), and explicit `get_artifact(..., delivery_id=None)` (still returns historical `status="ok"` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only guard inside `get_artifact` checking committed `rec.status`).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` re-enables pre-restore Deliveries on the restored active head `rev2` while superseded `rev1` and non-restored `DORMANT` Deliveries remain `no_longer_eligible` — cross-checked under `Stage-2 Round-6 F1` & `M3`).
   3. Old binaries/data, version fences: `holds` (`rec.status` is inspected on exact resolved `SkillRef`).
   4. Every path to same invariant: `fixed here` (`search_knowledge`, `prepare_task`, and now Delivery `get_artifact` all block unpinned `DORMANT` delivery while allowing explicit historical lookup & pinned refs).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded read against committed store status).
   6. Authority, identity, scope: `fixed here` (`cur_pin == skill_ref` remains eligible for pinned repo; unpinned repo `cur_pin is None` returns `no_longer_eligible`).
   7. Fail closed at limits/unknown: `fixed here` (any non-`ACTIVE` unpinned status in Delivery fails closed with `no_longer_eligible` and `served_receipt_id=None`).
   8. What actually left and to whom: `fixed here` (zero dormant bytes or `served_receipt_id` leave on unpinned Delivery reads).
   9. World outside daemon: `not applicable` (in-memory store bytes only).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` extended with pre-sweep `rev2`/`rev1` unpinned Deliveries, pinned Delivery, and post-restore Delivery + `serve_dormant_preexisting_delivery_unpinned` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F3 (Lens 4, 7, 8: Dotted numeric & Unicode UTF-8 POSIX paths across §8.7 project-content gate)
1. **Invariant:** The §8.7 `project-content` gate must detect both single- and multi-component absolute POSIX paths containing dotted numeric tokens and Unicode UTF-8 characters (raw and backticked) uniformly across all promotion/merge/default-switch gates while permitting clean relative paths, versions, and numeric ratios.
2. **Sibling sweep:** Unified `_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+"` across both `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE`, removed the `(?!\d+\.\d+)` carveout (clean ratios `1/2.5` stay excluded by delimiter lookbehind `(?<=[\s(\[\"'=,:`])`), and aligned both lookbehinds so Unicode relative paths such as `notes/données/résumé.md` pass cleanly; checked `_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, resource filenames (`check_project_content`), `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch`, and `commit_batch_promotion` (all call `_scan_text_for_paths_and_idents` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure regex validator function).
   2. Restore, rollback, migration: `not applicable` (stateless validation function).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope regex; §19 locks production patterns).
   4. Every path to same invariant: `fixed here` (`_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE` use shared `_POSIX_SEG_CHARS` across resource names and bodies on batch, merge, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless deterministic scan).
   6. Authority, identity, scope: `holds` (blocks un-sanitized project paths across both prose and code spans before `OWNER` scope entry).
   7. Fail closed at limits/unknown: `fixed here` (`/2026.1`, `` `/2026.1` ``, `/données`, `` `/données` ``, `/team/données/file.md`, and `/dự-án/notes` fail closed; clean controls `docs/runbook.md`, `notes/données/résumé.md`, `v2.1`, `1/2.5` pass).
   8. What actually left and to whom: `fixed here` (prevents dotted numeric & non-ASCII root path disclosure).
   9. World outside daemon: `not applicable` (scans resource bytes in memory, not host paths).
   10. Evidence and oracles: `fixed here` (expanded `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` to 18 cases, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` + `drop_unicode_and_dotted_numeric_path_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-5 F4 (Lens 4, 6, 10: Enforce enrolled `SignerRecord.public_key` & `key_digest` in `_verify_signed_approval`)
1. **Invariant:** Approval signature verification must validate and verify signatures directly against the enrolled `public_key` and `key_digest` on the active `SignerRecord`, never trusting an unchecked private key object stored alongside the record.
2. **Sibling sweep:** Added `_expected_signer_key_digest` and `verify_enrolled_signer_signature`, removed private-key storage from `FixturePromotionStore.signers: dict[str, SignerRecord]` (keeping `add_signer(enrollment, key=...)` API compatibility and `revoke_signer` cleanly), and updated `_verify_signed_approval` (shared by `commit_batch_promotion`, `approve_variant_merge`, and `apply_default_switch`); checked `self.signers` usages repository-wide via `rg` (zero external consumers unpack tuples — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only cryptographic verification before mutating store).
   2. Restore, rollback, migration: `holds` (`trust_generation` and `SignerRecord.revoked` / `key_digest` checks remain intact post-restore).
   3. Old binaries/data, version fences: `holds` (enforces exact OpenSSH `ssh-ed25519` wire framing and SHA-256 `key_digest` format matching `SignerEnrollment`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch all flow through `_verify_signed_approval` -> `verify_enrolled_signer_signature`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless cryptographic check).
   6. Authority, identity, scope: `fixed here` (validates `signer.key_digest == expected_digest` and verifies signature against decoded `Ed25519PublicKey` from `signer.public_key`).
   7. Fail closed at limits/unknown: `fixed here` (malformed SSH key line, length mismatch, non-`ssh-ed25519` key type, `key_digest` mismatch, or bad signature all return `False` -> `(UNAUTHENTICATED, "invalid_approval_signature")`).
   8. What actually left and to whom: `not applicable` (store no longer retains signer private keys in memory).
   9. World outside daemon: `not applicable` (in-memory signature check against enrolled `SignerRecord`).
   10. Evidence and oracles: `fixed here` (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops` + `drop_signer_key_digest_check` & `drop_signer_enrolled_pubkey_verify` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F5 (Lens 6, 10: Derived rate properties on `DefaultSwitchProposal` + failure-only drift coverage)
1. **Invariant:** Decision statistics exposed on `DefaultSwitchProposal` must be derived from its digested, live-verified integer outcome counts rather than stored as independent unchecked floats.
2. **Sibling sweep:** Converted `candidate_success_rate` and `default_success_rate` on `DefaultSwitchProposal` to `@property`s computed from `(succeeded_count / total_count) if total_count > 0 else 0.0`, removed redundant float args in `evaluate_default_switch`, checked `proposal_digest()` & `apply_default_switch` (all 7 integer counts signed and re-verified live — holds), and added `@reviewer` `#47` failure-only drift (`default_failure_only_drifted_still_eligible`) alongside zero-sample control (`default_total_count == 0`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure `@property` calculation on frozen proposal dataclass).
   2. Restore, rollback, migration: `holds` (derived properties stay consistent across any retained proposal).
   3. Old binaries/data, version fences: `holds` (`proposal_digest()` already excludes raw floats and hashes exact canonical integers).
   4. Every path to same invariant: `holds` (every reader of `.candidate_success_rate` / `.default_success_rate` reads directly from signed integer counts).
   5. Concurrency, shutdown, cutoffs: `not applicable` (immutable frozen dataclass properties).
   6. Authority, identity, scope: `fixed here` (untrusted caller-injected float rates cannot even be constructed on `DefaultSwitchProposal`).
   7. Fail closed at limits/unknown: `fixed here` (zero-sample `total_count == 0` returns `0.0` cleanly without `ZeroDivisionError`; failure-only `default_total_count` drift fails closed in `apply_default_switch`).
   8. What actually left and to whom: `not applicable` (internal statistics computation only).
   9. World outside daemon: `not applicable` (in-memory arithmetic only).
   10. Evidence and oracles: `fixed here` (`test_default_switch_proposal_derives_rates_from_signed_counts_and_handles_zero_samples` + `default_failure_only_drifted_still_eligible` -> `drop_default_switch_evidence_drift_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F6 (Lens 1, 4, 10: Include delivery/receipt state in `PromotionStateSnapshot` & fix second merge baseline)
1. **Invariant:** Refusal state snapshots must cover all mutable delivery and server-receipt maps, and negative-path tests must capture baseline state immediately before the refused operation and assert `assert_promotion_state_unchanged`.
2. **Sibling sweep:** Added `deliveries`, `issued_served_receipts`, and `dormancy_refreshed_receipts` to `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged`; fixed `test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion` to capture `before_second` *after* `_signed_merge` and call `assert_promotion_state_unchanged`; audited every other `capture_state` call in `test_sp4_skill_promotion.py` via `rg` (all other refused cases already capture immediately before the refused call and call `assert_promotion_state_unchanged` — holds).
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (any unintended mutation to `deliveries`, `issued_served_receipts`, or `dormancy_refreshed_receipts` is now caught across every refusal matrix).
   2. Restore, rollback, migration: `holds` (complete state invariant snapshot across operations).
   3. Old binaries/data, version fences: `not applicable` (test-oracle snapshot dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `fixed here` (shared `capture_state` + `assert_promotion_state_unchanged` fixed across all tests, including second merge approval).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous snapshot check).
   6. Authority, identity, scope: `holds` (`deliveries` binds `(principal_id, repo_id, task_id, refs)`).
   7. Fail closed at limits/unknown: `holds` (exact map/set equality assertions fail closed on any diff).
   8. What actually left and to whom: `holds` (existing `evidence_acl` invariant retained).
   9. World outside daemon: `not applicable` (in-memory store dictionaries).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `drop_deliveries_and_receipts_snapshot_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§5, §6, and §7 updated).

#### Stage-2 Round-5 F7 (Lens 10: Non-coincident `promotion_queue` ranking & deterministic tie-break oracle + mutant)
1. **Invariant:** Queue priority tests must verify that `reuse_read_ack_count` outranks insertion order and lexical `skill_id` order, with deterministic tie-breaking on equal reuse counts.
2. **Sibling sweep:** Added `test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id` inserting `skill-alpha-low` (1), `skill-beta-mid` (3), and `skill-zeta-high` (9) plus equal-count `skill_id`, `revision_epoch`, and `revision` tie-break records out of order; audited `promotion_queue` (`sp4_promotion_fixtures.py`) sort key `(-rec.reuse_read_ack_count, rec.ref.skill_id, rec.ref.revision_epoch, rec.ref.revision)` (already deterministic — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure read-only sort over `project_heads`).
   2. Restore, rollback, migration: `holds` (`revision_epoch` breaks ties deterministically across restore epochs).
   3. Old binaries/data, version fences: `holds` (uses full `SkillRef` tuple tie-breakers).
   4. Every path to same invariant: `holds` (`promotion_queue` is the single queue ranking API).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous read query).
   6. Authority, identity, scope: `holds` (filters to `owner_id`, `source_repo_id`, `PROJECT`, `ACTIVE`, non-quarantined).
   7. Fail closed at limits/unknown: `holds` (quarantined heads remain excluded).
   8. What actually left and to whom: `not applicable` (owner-local queue ordering).
   9. World outside daemon: `not applicable` (in-memory list sort).
   10. Evidence and oracles: `fixed here` (`test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id` + `drop_promotion_queue_reuse_sort` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 M1 (Lens 3, 4, 10: Reserved collision keys tested across batch, merge, and default switch builders)
1. **Invariant:** Resource-digest namespace isolation tests must exercise every top-level reserved subject key as well as indexed keys across all approval message builders.
2. **Sibling sweep:** Extended `test_approval_wire_roundtrip_across_batch_merge_and_default_switch` so batch tests `"manifest"` + `"skill_ref"`, merge tests `"merge_proposal"` + `"source_a_ref"`, and default switch tests `"proposal"` + `"candidate_ref"` with exact wire key set assertions; verified all 3 `build_*_approval_message` builders share disjoint `:res:` prefixes (`item:{idx}:res:`, `merged:res:`, `candidate:res:`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure message builder test).
   2. Restore, rollback, migration: `not applicable` (pure message builder test).
   3. Old binaries/data, version fences: `fixed here` (tests both reserved top-level and indexed key names across all 3 builders).
   4. Every path to same invariant: `fixed here` (added dedicated mutants `collide_merge_and_default_resource_digest_keys` and `collide_default_switch_resource_digest_keys` alongside batch mutant).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic message builder).
   6. Authority, identity, scope: `holds` (wire round-trip `canonical_bytes()` verified intact).
   7. Fail closed at limits/unknown: `holds` (`_kernel_approval` rejects duplicate resource digest names cleanly when unprefixed).
   8. What actually left and to whom: `not applicable` (SHA-256 digest map keys only).
   9. World outside daemon: `not applicable` (in-memory builder).
   10. Evidence and oracles: `fixed here` (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch` + 3 collision mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 M2 (Lens 10, 11 / §20 case 15: Traceable commands, `superbrain.__file__`, & artifact digests in §7)
1. **Invariant:** Reported verification and mutation claims must link to exact runnable commands, interpreter resolution paths (`superbrain.__file__`), RED-before-fix outcomes, and immutable SHA-256 artifact/config digests without leaking host-private directories.
2. **Sibling sweep:** Updated §7 of `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` with Initial RED + Stage-2 Round-5 RED counts, `pyproject.toml` and owned-file SHA-256 digests, Py 3.14.3 and Py 3.11.9 commands + `superbrain.__file__` resolution notes, and full `51`-entry mutant table matching `scratch/run_mutations.py`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation traceability table only).
   2. Restore, rollback, migration: `not applicable` (documentation traceability table only).
   3. Old binaries/data, version fences: `not applicable` (documentation traceability table only).
   4. Every path to same invariant: `holds` (initial RED, Round-5 RED, Py 3.14, Py 3.11, static gates, and mutation runs all documented consistently).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation traceability table only).
   6. Authority, identity, scope: `holds` (explicit `fixture` scope and zero host private-path leaks preserved).
   7. Fail closed at limits/unknown: `not applicable` (documentation traceability table only).
   8. What actually left and to whom: `not applicable` (documentation traceability table only).
   9. World outside daemon: `not applicable` (documentation traceability table only).
   10. Evidence and oracles: `fixed here` (historical Round-5 receipts updated alongside Stage-2 Round-6 `F7` receipts in §7).
   11. Document agrees with itself: `fixed here` (all 58 fix notes Stage-1..Round-6 contain explicit 1..11 reasoned rows and match §1–§8).

### Stage-2 Round-6 Fix Notes (`@codex-reviewer` `#73`: F1–F7, M1–M4)

#### Stage-2 Round-6 F1 (Lens 4, 6, 10: `create_delivery` enforces `prepare_task` nomination; Delivery retry tracks live eligibility)
1. **Invariant:** Delivery creation may only mint bundles for `SkillRef`s currently nominated by §8.8 resolution (`pin` > `project head` > `owner default`), separate from pre-existing Delivery retry checks against live quarantine and nomination.
2. **Sibling sweep:** Audited `create_delivery` (`tests/support/sp4_promotion_fixtures.py`: now checks non-empty `skill_refs`, repo visibility `NOT_FOUND`, and `ref in {c.skill_ref for c in self.prepare_task(principal, repo_id)}` raising `skill_ref_not_nominated`), Delivery `get_artifact` (checks `_is_quarantined` then `_candidate_for_group(..., include_dormant_pinned=True)` returning `no_longer_eligible` when pin shifts, head supersedes, or unpinned variant goes dormant), `_candidate_for_group`, and all test helpers (`_setup_default_group_with_evidence` pins `repo-cand-1`/`repo-cand-2` for `var_b` evidence while keeping `repo-y` unpinned; added `test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs` and updated existing pre-existing-delivery retry setup).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validation runs before incrementing `_delivery_seq` or writing `self.deliveries`).
   2. Restore, rollback, migration: `holds` (`prepare_task` and `_candidate_for_group` resolve across live `restore_epoch`, `repo_pins`, `owner_heads`, and `owner_defaults`).
   3. Old binaries/data, version fences: `holds` (nomination matches full 4-tuple `SkillRef`).
   4. Every path to same invariant: `fixed here` (`create_delivery` delegates directly to `prepare_task` and visibility checks, while Delivery `get_artifact` checks `_candidate_for_group(..., include_dormant_pinned=True)`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (deliveries created *before* supersession, pin change, or dormancy still fail safely at `get_artifact` retry time).
   6. Authority, identity, scope: `fixed here` (cross-repo private `PROJECT` refs fail `NOT_FOUND`; unnominated/superseded/dormant refs fail `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (empty `skill_refs`, non-default candidate, older revision, and unpinned dormant ref fail closed).
   8. What actually left and to whom: `holds` (`redacted` still beats `no_longer_eligible`, returning `{}` resources and `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory delivery table without host IPC).
   10. Evidence and oracles: `fixed here` (`test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs` + `drop_create_delivery_nomination_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated, eliminating `Stage-2 Round-5 F2` contradiction under `M3`).

#### Stage-2 Round-6 F2 (Lens 5, 6, 8, 10: `principal_id` authentication & server `served_at` dormancy attribution)
1. **Invariant:** Usage attribution and dormancy refresh must authenticate the reporting principal against the server-issued `ServedReceiptRecord` and compute idle timing solely from server-recorded `served_at`, never trusting unauthenticated `principal_id`s or caller-chosen `observed_at` timestamps.
2. **Sibling sweep:** Added `principal_id: str | None = None` to `SkillUsageEvent`, `served_at: datetime` to `ServedReceiptRecord`, `now: datetime | None = None` to `get_artifact`, `authenticated_usage_indices: set[int]` to `FixturePromotionStore`, shared `_verify_receipt_binding(ev, usage_idx)` helper used by both `record_usage(..., principal=...)` and `_is_verified_delivery_event`, rejected backdated `ev.observed_at < rcpt.served_at`, enforced `rcpt.served_at > prev` in `record_usage` using `rcpt.served_at`, updated all `mcp_delivery` callers (`_record_delivery_usage`, `u-empty-task`, etc.), and added `test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` plus `mid_t2` stale-receipt non-regression check.
3. **Lens table:**
   1. Crash between durable steps: `holds` (`issued_served_receipts` records server `served_at` atomically during `ok` Delivery reads).
   2. Restore, rollback, migration: `holds` (`restore_dormant_variant(..., now=...)` and server `rcpt.served_at` remain monotonic).
   3. Old binaries/data, version fences: `holds` (`principal_id` defaults `None` safely; unauthenticated `mcp_delivery` events do not count).
   4. Every path to same invariant: `fixed here` (`record_usage`, `evaluate_default_switch`, and `sweep_dormant_variants` all depend on `_verify_receipt_binding` + server `rcpt.served_at`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (dormancy timing uses `rcpt.served_at`, immune to caller-backdated or forward-claimed `observed_at = t0 + 89d` or stale `rcpt_1` out-of-order replay).
   6. Authority, identity, scope: `fixed here` (`record_usage` authenticates `principal`, registered identity, `owner_id`, repo `grants`, and `rcpt.principal_id`).
   7. Fail closed at limits/unknown: `fixed here` (wrong `principal_id`, `None` `principal_id`, missing `principal` caller, or spoofed caller fail cleanly without consuming the receipt or advancing `variant_activity`).
   8. What actually left and to whom: `holds` (unauthorized principals cannot consume another principal's `ServedReceiptRecord` or refresh group dormancy).
   9. World outside daemon: `not applicable` (in-memory store with deterministic injected `now` clock).
   10. Evidence and oracles: `fixed here` (`test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` + `drop_usage_principal_check`, `use_caller_observed_at_for_dormancy`, & updated `allow_receipt_dormancy_replay` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 F3 (Lens 4, 10: `record_usage` updates live `reuse_read_ack_count` on `SkillScope.PROJECT` heads)
1. **Invariant:** `promotion_queue` priority must reflect live successful verified in-repo `ReadAck`s accrued through `record_usage` on eligible `SkillScope.PROJECT` head revisions, isolated from `OWNER`-scope default-switch and dormancy ledgers.
2. **Sibling sweep:** Refactored `_verify_receipt_binding` (scope-agnostic receipt verification) vs `_is_verified_delivery_event` (`OWNER` scope only for `evaluate_default_switch` & `variant_activity`); extended `record_usage` `elif rec.scope is SkillScope.PROJECT:` branch to enforce `event.repo_id == rec.source_repo_id`, active `project_heads` match, `has_read_ack`, non-empty `read_ack_id`, `task_succeeded`, and 1-to-1 deduplication via `consumed_project_ack_receipts` / `consumed_project_ack_ids` before incrementing `reuse_read_ack_count`; checked `promotion_queue` (reads live `self.skills[ref].reuse_read_ack_count` — holds) and added `test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory dict update; deduplication sets populate alongside `self.skills[rec.ref]`).
   2. Restore, rollback, migration: `holds` (`project_heads` & `SkillRef` match exact repo head revision).
   3. Old binaries/data, version fences: `holds` (existing seeded fixture counters and live incremented counters share `reuse_read_ack_count`).
   4. Every path to same invariant: `fixed here` (`record_usage` shares `_verify_receipt_binding` across `OWNER` and `PROJECT`, keeping `OWNER` default-switch/dormancy isolated from `PROJECT` queues).
   5. Concurrency, shutdown, cutoffs: `fixed here` (duplicate `served_receipt_id` & `read_ack_id` retries stay 1-to-1 idempotent).
   6. Authority, identity, scope: `fixed here` (cross-repo `create_delivery` denied `NOT_FOUND`; wrong caller principal ignored; non-head project revision excluded).
   7. Fail closed at limits/unknown: `fixed here` (`has_read_ack=False`, `task_succeeded=False`, reused receipt, and reused `read_ack_id` leave `reuse_read_ack_count == 0`).
   8. What actually left and to whom: `not applicable` (`PROJECT` counters remain owner/source-repo internal queue metadata).
   9. World outside daemon: `not applicable` (in-memory store ledger).
   10. Evidence and oracles: `fixed here` (`test_promotion_queue_tracks_verified_project_read_acks_via_record_usage` + `drop_project_reuse_ack_increment` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 F4 (Lens 4, 6, 7: Threshold config bounds `< 1`/`bool` & live store policy enforcement)
1. **Invariant:** Both `evaluate_default_switch` and `apply_default_switch` must reject malformed (`< 1` or boolean) threshold configurations and enforce the store's live configured policy thresholds rather than trusting weaker caller-supplied or previously signed proposal configurations.
2. **Sibling sweep:** Added `_require_strict_positive_int` + `__post_init__` validation to `DefaultThresholdConfig` (`min_read_acks`, `min_distinct_repos`, `min_distinct_tasks_single_repo`, `isinstance(..., bool)` guard on `require_non_inferior_success_rate`) and `DormantThresholdConfig` (`idle_days`), added `self.default_threshold_config` and `set_default_threshold_config` on `FixturePromotionStore`, enforced live store floor checks (`threshold_below_store_policy`) inside `evaluate_default_switch`, enforced `proposal.threshold_config != self.default_threshold_config` (`threshold_policy_changed`) + `config=self.default_threshold_config` inside `apply_default_switch`, updated `test_default_switch_threshold_boundary_read_ack_only(threshold_n=3)` to configure the store explicitly, and added `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (policy checks precede `consumed_nonces` and `owner_defaults` mutations).
   2. Restore, rollback, migration: `fixed here` (tightening `default_threshold_config` after proposal signing invalidates stale weak proposals at `apply_default_switch`).
   3. Old binaries/data, version fences: `holds` (`threshold_config` serialized canonically inside `DefaultSwitchProposal.proposal_digest()`).
   4. Every path to same invariant: `fixed here` (`DefaultThresholdConfig`, `DormantThresholdConfig`, `evaluate_default_switch`, and `apply_default_switch` all enforce positive integer bounds and store policy).
   5. Concurrency, shutdown, cutoffs: `fixed here` (TOCTOU window where store policy tightens between evaluation and commit fails closed `REVISION_CONFLICT`).
   6. Authority, identity, scope: `fixed here` (caller/proposal config cannot undercut `store.default_threshold_config`).
   7. Fail closed at limits/unknown: `fixed here` (`0`, `-1`, and `bool` values raise `INVALID_INPUT`; weaker configs return `threshold_below_store_policy` / raise `threshold_policy_changed`).
   8. What actually left and to whom: `holds` (`owner_defaults` & `repo_pins` unchanged on refusal).
   9. World outside daemon: `not applicable` (in-memory store configuration).
   10. Evidence and oracles: `fixed here` (`test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` + `drop_threshold_config_positive_bounds`, `drop_evaluate_and_apply_live_threshold_policy_check`, `drop_apply_live_threshold_policy_check` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, & §7 updated).

#### Stage-2 Round-6 F5 (Lens 4, 7, 8: Trailing `/` on multi-segment POSIX paths in §8.7 `project-content` gate)
1. **Invariant:** The §8.7 `project-content` gate must detect multi-segment absolute POSIX directory paths ending in `/` identically to paths without trailing slashes, in both raw prose and inline backticks, across all promotion/merge/default-switch gates while allowing clean relative directory paths.
2. **Sibling sweep:** Updated `_ABS_POSIX_MULTI_RE` in `sp4_promotion_fixtures.py` with optional trailing `/?` before the shared boundary lookahead; verified `_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `check_project_content` (shared by `_validate_promotion_item`, `propose_variant_merge`, `approve_variant_merge`, and `apply_default_switch` — holds); added 4 failing trailing-slash cases (`/team/données/`, `` `/team/données/` ``, `/builds/cache/`, `` `/builds/cache/` ``) to `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` and verified `builds/cache/` / `notes/données/` positive controls in `test_project_content_gate_allows_clean_relative_paths`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless regex validation helper).
   2. Restore, rollback, migration: `not applicable` (stateless regex validation helper).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope regex; production patterns finalize in §19).
   4. Every path to same invariant: `fixed here` (single `_ABS_POSIX_MULTI_RE` invoked across batch, merge propose/approve, and default switch on both resource names and bodies).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure synchronous string scan).
   6. Authority, identity, scope: `holds` (`owner` scope content boundary).
   7. Fail closed at limits/unknown: `fixed here` (arbitrary multi-segment POSIX directory paths with trailing `/` fail closed raw and backticked while `builds/cache/` and `notes/données/` pass).
   8. What actually left and to whom: `fixed here` (prevents project directory path leaks such as `/builds/cache/` and `/team/données/`).
   9. World outside daemon: `not applicable` (in-memory string scan, no host filesystem calls).
   10. Evidence and oracles: `fixed here` (22-case gate sweep + `drop_multi_segment_trailing_slash_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, & §7 updated).

#### Stage-2 Round-6 F6 (Lens 1, 4, 6, 10, 11: Full authority/policy/seq/ledger snapshot coverage & complete refusal assertions)
1. **Invariant:** Refusal state snapshots must cover all mutable authority, policy, configuration, ledger, and monotonic sequence fields alongside skills/deliveries/ACLs, and every negative-path test must snapshot *after* test tampering setup and assert complete state preservation.
2. **Sibling sweep:** Added `repo_policies`, `grants`, `registered_principals`, `checkout_ids`, `signers`, `trust_generation`, `restore_epoch`, `policy_locked`, `default_threshold_config`, `consumed_project_ack_receipts`, `consumed_project_ack_ids`, `authenticated_usage_indices`, `delivery_seq`, and `receipt_seq` to `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged`; verified `_run_tamper_cases` captures `before` *after* mutating `store.signers[signer_id]`; verified merge-target collisions (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`), unauthorized `restore_dormant_variant`, and `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` capture before-state and call `assert_promotion_state_unchanged`; extended `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` across all new snapshot fields.
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (any silent mutation to signers, repo policies, trust generation, restore epoch, policy lock, threshold config, ack ledgers, or monotonic sequence counters is caught).
   2. Restore, rollback, migration: `holds` (`restore_epoch`, `trust_generation`, `policy_locked` verified unchanged on refusal).
   3. Old binaries/data, version fences: `not applicable` (test-oracle snapshot dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `fixed here` (single shared `capture_state` + `assert_promotion_state_unchanged` across all negative suites).
   5. Concurrency, shutdown, cutoffs: `fixed here` (monotonic `_delivery_seq` & `_receipt_seq` mutations caught too).
   6. Authority, identity, scope: `fixed here` (`signers`, `repo_policies`, `grants`, `registered_principals`, `checkout_ids` all covered; `_run_tamper_cases` captures `before` with tampered signer already staged).
   7. Fail closed at limits/unknown: `holds` (exact equality checks fail closed on any diff).
   8. What actually left and to whom: `holds` (`evidence_acl` probes and ACL error propagation retained).
   9. World outside daemon: `not applicable` (in-memory store attributes).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `drop_authority_and_seq_snapshot_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §5, & §7 match exact snapshot fields).

#### Stage-2 Round-6 F7 (Lens 10, 11: Reproducible RED, SHA-256 artifact digests, & per-mutant command/assertion receipts in §7)
1. **Invariant:** Verification and mutation receipts in §7 must record reproducible baseline/RED node IDs, immutable SHA-256 digests of the verified files and external mutation script, and exact per-mutant target filters and failure observations without leaking host paths or committing scratch scripts.
2. **Sibling sweep:** Audited §7 against `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`, `pyproject.toml`, and external `<scratch>/run_mutations.py`; added Round-6 RED `11 failed, 130 passed in 2.70s` exact failing node IDs on `bb1fa98`, added SHA-256 digest of `run_mutations.py`, documented exact per-mutant isolation and `pytest` command template, and expanded §7 mutation receipts to all `62/62` killed mutants with observed assertion failure summaries.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (verification traceability documentation only).
   2. Restore, rollback, migration: `not applicable` (verification traceability documentation only).
   3. Old binaries/data, version fences: `not applicable` (verification traceability documentation only).
   4. Every path to same invariant: `fixed here` (Initial RED, Round-5 RED, Round-6 RED, Py 3.14 & Py 3.11 GREEN, static checks, and 62/62 mutant runs all aligned).
   5. Concurrency, shutdown, cutoffs: `not applicable` (verification traceability documentation only).
   6. Authority, identity, scope: `holds` (`0` `src/` edits; strictly 3 owned files tracked in git; `<scratch>` / `<ws>` placeholders preserve privacy).
   7. Fail closed at limits/unknown: `not applicable` (verification traceability documentation only).
   8. What actually left and to whom: `holds` (external scratch harness NOT committed to git).
   9. World outside daemon: `holds` (exact `PYTHONPATH` and interpreter targets documented cleanly).
   10. Evidence and oracles: `fixed here` (all SHA-256 digests, `150 passed`, `11 failed, 130 passed` node IDs, and `62/62` mutant receipts verified directly from tool output).
   11. Document agrees with itself: `fixed here` (§7 & §8 align 1-to-1).

#### Stage-2 Round-6 M1 (Lens 10: Distinct receipts per `delivery_id` read & unshadowed unused-receipt wrong-`task_id` assertion)
1. **Invariant:** Multiple `ok` reads on the same `delivery_id` must issue distinct `ServedReceiptRecord` IDs, and single-field negative tests (`rcpt.task_id != ev.task_id`) must test an unused receipt so replay deduplication cannot mask a binding failure.
2. **Sibling sweep:** Verified `get_artifact` (`_receipt_seq` issues fresh `rcpt-{seq}` per OK delivery read — holds), and `test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` (`r1` & `r1_again` assert `rcpt_1 != rcpt_pre and rcpt_1b != rcpt_1`; `u-wrong-task-unused` tests `rcpt_1b` BEFORE `rcpt_1` is consumed, then checks `u-real-1`, `u-replay-*`, and stale `rcpt_1` replay after `dlv_2`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test oracle strengthening over existing `_receipt_seq`).
   2. Restore, rollback, migration: `holds` (receipt binding preserves `SkillRef` epoch/revision/digest).
   3. Old binaries/data, version fences: `not applicable` (fixture test coverage).
   4. Every path to same invariant: `fixed here` (fresh unused `rcpt_1b` proves wrong-`task_id` fails cleanly without `seen_receipts` masking).
   5. Concurrency, shutdown, cutoffs: `holds` (two concurrent reads on one `delivery_id` mint distinct receipts).
   6. Authority, identity, scope: `holds` (`task_id` mismatch never counts or moves `variant_activity`).
   7. Fail closed at limits/unknown: `holds` (`valid_read_ack_count == 0` when `rcpt_1b` tested with wrong `task_id`).
   8. What actually left and to whom: `not applicable` (ledger attribution test only).
   9. World outside daemon: `not applicable` (in-memory store test).
   10. Evidence and oracles: `fixed here` (`drop_receipt_binding_and_retroactive_check` killed cleanly).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 M2 (Lens 6, 7, 10: Enforce SK-vs-non-SK key/channel pairing on `SignerRecord`)
1. **Invariant:** Signer verification must reject mismatches between `SignerRecord.channel` (`SSH_SK`/`SSH_SK_VERIFIED` vs plain `SSH_KEY`) and the OpenSSH key algorithm prefix (`sk-*` vs `ssh-*`), aligning with `_kernel_approval.py`.
2. **Sibling sweep:** Updated `_expected_signer_key_digest` in `sp4_promotion_fixtures.py` to enforce `is_sk == (signer.channel in (ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED))`, checked `verify_enrolled_signer_signature` (checks `expected_digest is None or signer.key_digest != expected_digest` — holds), and added `replace(base_rec, channel=ApprovalChannel.SSH_SK)` across all 3 operations in `test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure signature-verification helper).
   2. Restore, rollback, migration: `holds` (enrolled `SignerRecord`s enforce exact channel/key-type binding).
   3. Old binaries/data, version fences: `holds` (matches `src/superbrain/core/_kernel_approval.py:491-494`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch all verify via `_verify_signed_approval` -> `verify_enrolled_signer_signature` -> `_expected_signer_key_digest`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless cryptographic check).
   6. Authority, identity, scope: `fixed here` (plain `ssh-ed25519` signer cannot masquerade as `SSH_SK` or `SSH_SK_VERIFIED`).
   7. Fail closed at limits/unknown: `fixed here` (returns `None` -> `(UNAUTHENTICATED, "invalid_approval_signature")`).
   8. What actually left and to whom: `not applicable` (verification-only check).
   9. World outside daemon: `not applicable` (in-memory OpenSSH key check).
   10. Evidence and oracles: `fixed here` (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops` + `drop_signer_sk_channel_pair_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 M3 (Lens 2, 4, 10, 11: Align `restore_dormant_variant` pre-restore Delivery retry lifecycle)
1. **Invariant:** When a dormant variant is restored to `ACTIVE`, pre-restore unpinned Deliveries targeting its live active head become eligible again (`ok`), whereas superseded non-head Deliveries stay `no_longer_eligible` and pinned Deliveries follow their pinned revision.
2. **Sibling sweep:** Checked Delivery `get_artifact` (enforces live `_candidate_for_group(..., include_dormant_pinned=True)`), `prepare_task`, `sweep_dormant_variants`, `restore_dormant_variant`, `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md:856` (`Stage-2 Round-5 F2` row 2 reconciled), and `test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` (retried original `dlv_y_rev2` -> `ok` and original superseded `dlv_y_rev1` -> `no_longer_eligible` post-restore).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only Delivery check over committed store head & status).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` re-enables pre-restore active-head `dlv_y_rev2` while superseded `dlv_y_rev1` stays refused).
   3. Old binaries/data, version fences: `holds` (checks exact `SkillRef` against live `_candidate_for_group`).
   4. Every path to same invariant: `fixed here` (`get_artifact` Delivery retry and `prepare_task` share live `_candidate_for_group(..., include_dormant_pinned=True)`).
   5. Concurrency, shutdown, cutoffs: `holds` (superseded pre-restore `dlv_y_rev1` cannot resurrect past `rev2` head).
   6. Authority, identity, scope: `holds` (pinned `repo-x` stays on `rev1`; unpinned `repo-y` tracks live active head `rev2`).
   7. Fail closed at limits/unknown: `fixed here` (superseded or still-dormant refs return `no_longer_eligible` with `served_receipt_id=None`).
   8. What actually left and to whom: `holds` (`dlv_y_rev1` returns `resources={}` and `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory store delivery checks).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` + `allow_superseded_delivery_retry_post_restore` & `serve_dormant_preexisting_delivery_unpinned` killed).
   11. Document agrees with itself: `fixed here` (§6, §7, `Stage-2 Round-5 F2`, and `M3` aligned cleanly).

#### Stage-2 Round-6 M4 (Lens 3, 4, 10, 11: Exact `resource_digests` key sets across all three approval builders)
1. **Invariant:** Wire approval tests must assert exact full `resource_digests` key sets—covering every top-level subject key and indexed closure key—across batch, variant merge, and default switch builders rather than only subset containment.
2. **Sibling sweep:** Replaced `.issubset(...)` with exact `==` key-set assertions in `test_approval_wire_roundtrip_across_batch_merge_and_default_switch` across batch (`manifest`, `item:0:skill_ref`, `item:0:res:*`, `item:1:skill_ref`, `item:1:res:*`), merge (`merge_proposal`, `source_a_ref`, `source_b_ref`, `merged_skill`, `merged:res:*`), and default switch (`proposal`, `candidate_ref`, `current_default_ref`, `candidate:res:*`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (wire key-set test assertion).
   2. Restore, rollback, migration: `not applicable` (wire key-set test assertion).
   3. Old binaries/data, version fences: `fixed here` (all canonical wire keys asserted explicitly across `to_dict()`/`from_dict()`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch builders all tested with exact `==` sets).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic pure builder).
   6. Authority, identity, scope: `holds` (every top-level and item-prefixed resource digest binds unambiguously into `ApprovalMessage`).
   7. Fail closed at limits/unknown: `holds` (any missing or colliding digest key fails exact set equality).
   8. What actually left and to whom: `not applicable` (approval metadata key names only).
   9. World outside daemon: `not applicable` (in-memory JSON round-trip test).
   10. Evidence and oracles: `fixed here` (`collide_resource_digest_keys_with_skill_ref`, `collide_merge_and_default_resource_digest_keys`, `collide_default_switch_resource_digest_keys` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 aligned cleanly).
