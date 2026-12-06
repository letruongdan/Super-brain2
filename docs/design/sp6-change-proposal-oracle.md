# SP6 Stream D: Auto-Generated ChangeProposal Oracle & Signal Eligibility Design

- **spec_path:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`
- **spec_sha256:** `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`
- **base_commit:** `ea38307d415a539d7c2194e62f6ecb25585cb760`
- **Spec sections:** §§8.6, 8.7, 8.11, 11.1–11.4, 14.2, 19, §20#11/#19/#85/#92/#94/#100/#106
- **Plan section:** `docs/superpowers/plans/2026-12-06-sp6-parallel-work.md` (§D)

## 1. Architecture & Phase Separation

The oracle lives in pure domain logic ([models.py](../../src/superbrain/domain/improvement/proposal_gen/models.py), [generator.py](../../src/superbrain/domain/improvement/proposal_gen/generator.py), [oracle.py](../../src/superbrain/domain/improvement/proposal_gen/oracle.py)) and exposes typed frozen application DTOs with canonical JSON (`to_json()` / `superbrain.core.canonical.canonical_json`) in [sp6_proposals.py](../../src/superbrain/application/sp6_proposals.py) before any CLI formatting.

```
signal + evidence + WorldSnapshot
   │
   ├─► Phase 1: generate (PENDING)
   │     • Checks owner/repo scope, risk_policy_version, Q25 path ban (pre-approval!)
   │     • Routes dynamic bypasses (c3, dynamic c4, text-only project c6) without proposal
   │     • Verifies & deduplicates evidence on (task_id, session_ref, proof_digest)
   │     • Computes server RiskLevel via superbrain.core._kernel_approval (ignores client hint)
   │     • Checkout filesystem bytes: STRICTLY UNCHANGED
   │
   ├─► Phase 2: approve (APPROVED or INVALIDATED / REJECTED)
   │     • Re-runs Q25 + parent/target physical identity & digest + managed slice drift checks
   │     • Re-reads live PolicySnapshot (risk_policy_version, trust_generation, restore_epoch, repo_flags)
   │     • Verifies ApprovalMessage binding, single-use nonce, TTL, and live Layer-2 channel gate
   │     • Checkout filesystem bytes: STRICTLY UNCHANGED
   │
   └─► Phase 3: apply (APPLIED or INVALIDATED)
         • Verifies active grant + trust_generation + live policy + live target identity
         • Static targets (c1/c2/c4-static/c5/c7/c8): mutates only approved managed targets
         • Dynamic c6 (skill_activate / skill_promote): updates store head ONLY (0 files written)
```

## 2. Signal-to-Component Eligibility Matrix (`c1`–`c8`)

| Row ID | Component | Channel | Trigger Signal(s) | Proposal? / Bypass Reason | Scope & Affected Resources | Server Risk (`RISK_POLICY_VERSION=1`) | Expected Approval Conditions & Layer-2 | Open Decisions |
|---|---|---|---|---|---|---|---|---|
| `c1-static-guidance-block` | `c1` rule / system prompt | Static | `repeated_user_corrections` | **Yes** (`approve`/`apply`) | `checkout`: `CLAUDE.md#managed_block`, `AGENTS.md#managed_block` | `low` inside guidance block; `high` if `outside_guidance_block`, `executable`, or `command_reference` | `SIGNER_CHANNELS`; `terminal` allowed ONLY when `>=1` shell harness connected AND all shell harnesses `Layer2State.VERIFIED` | `DEC-SP6-P01`, `DEC-SP6-P02`, `DEC-SP6-P05` |
| `c2-static-guardrail` | `c2` guardrail | Static | `guardrail_gap_observed` | **Yes** (`approve`/`apply`) | `checkout`: `.claude/settings.local.json#permissions.ask` | Always `high` (`_ALWAYS_HIGH_COMPONENTS`) | `SIGNER_CHANNELS` only (`passkey_uv`, `ssh_sk_verified`, `ssh_sk`, `ssh_key`); `terminal` always forbidden | `DEC-SP6-P01`, `DEC-SP6-P03` |
| `c3-dynamic-lesson` | `c3` memory / lesson | Dynamic | `standalone_lesson_verified` | **No** — Dynamic lesson lifecycle (`candidate -> verified -> conflict_check -> active`) | `project`/`owner`: `store:lessons` (via `prepare_task` / `get_artifact`) | N/A for file ChangeProposal (`lesson_confirm` is a separate action) | Verified `tool_observed` proof(s) via `verify_evidence_for_request` (`user_confirmed` disallowed; `lesson_confirm` is separate); never writes harness files | `DEC-SP6-P01` |
| `c4-dynamic-tool-guidance` | `c4` tool guidance (MCP) | Dynamic | `tool_guidance_update` | **No** — Served dynamically via `prepare_task` / `get_artifact` | `project`/`owner`: `store:tool_guidance` | N/A (no static file mutation) | Verified store delivery; never writes harness files | `DEC-SP6-P01` |
| `c4-static-guidance-block` | `c4` tool guidance (block) | Static | `tool_guidance_update`, `repeated_user_corrections` | **Yes** (`approve`/`apply`) | `checkout`: `CLAUDE.md#tool-guidance`, `AGENTS.md#tool-guidance` | `low` inside managed guidance block without exec/cmd; `high` otherwise | `SIGNER_CHANNELS`; `terminal` iff `low` AND all shell harnesses `Layer2State.VERIFIED` | `DEC-SP6-P01`, `DEC-SP6-P02`, `DEC-SP6-P05` |
| `c5-static-subagent` | `c5` subagent | Static | `subagent_workflow_pattern` | **Yes** (`approve`/`apply`) | `checkout`: `.claude/agents.json#managed_subagent` | Always `high` (`_ALWAYS_HIGH_COMPONENTS`) | `SIGNER_CHANNELS` only; `terminal` forbidden | `DEC-SP6-P01`, `DEC-SP6-P03` |
| `c6-dynamic-project-text-bypass` | `c6` skill (text-only `project`) | Dynamic | `repeated_successful_strategy`, `skill_served_repeated_failures` | **No** — Repo-isolated text-only skill stored directly via `submit_episode`; served as data via MCP | `project`: `store:skill_revision_project_text` (0 checkout files) | N/A (`skill_status=stored` when `manual_submission=true`) | Privacy filter pass + repo isolation; **bypasses ChangeProposal** (§8.6, §8.7, §8.11) | `DEC-SP6-P06` |
| `c6-dynamic-script-activate` | `c6` skill (script / exec / cmd ref) | Dynamic | `repeated_successful_strategy`, `skill_served_repeated_failures` | **Yes** (`skill_activate`, `skill_status=pending_approval`) | `project`/`owner`: `store:skill_revision_pending_approval` (0 harness skill dir files!) | Always `high` (`SKILL_ACTIVATE in ALWAYS_HIGH_ACTIONS` + `executable`/`command_reference`) despite client `low` hint (§20#19) | `SIGNER_CHANNELS` only; signs full 4-tuple `(skill_id, revision_epoch, revision, digest)`, resource closure, and scope; Q25 paths rejected pre-approval (§20#92) | `DEC-SP6-P01`, `DEC-SP6-P03` |
| `c6-dynamic-promote-owner` | `c6` skill (`owner` promote) | Dynamic | `skill_promote_to_owner` | **Yes** (`skill_promote`) | `owner`: `store:skill_owner_promotion` (0 checkout files) | `low` for clean text-only; `high` if script/exec attached | `SIGNER_CHANNELS` (`terminal` iff text-only + `Layer2State.VERIFIED`); requires `project_content_clean=true` (§8.7) | `DEC-SP6-P01`, `DEC-SP6-P05` |
| `c6-dynamic-publish-public` | `c6` skill (`public` bundle) | Dynamic | `skill_publish_to_public` | **Yes** (`skill_publish`) | `public`: `public_bundle:manifest` | Always `high` (`SKILL_PUBLISH in ALWAYS_HIGH_ACTIONS`) | `SIGNER_CHANNELS` only; filtered bytes, license/distribution rights, revocation list, no internal refs (Stream C boundary) | `DEC-SP6-P03` |
| `c7-static-script` | `c7` script | Static | `script_automation_candidate` | **Yes** (`approve`/`apply`) | `checkout`: `scripts/verify_build.py` (outside skill/internal dirs) | Always `high` (`_ALWAYS_HIGH_COMPONENTS` + `executable=True`) | `SIGNER_CHANNELS` only; `terminal` forbidden | `DEC-SP6-P01`, `DEC-SP6-P03` |
| `c8-static-plugin-hook-mcp` | `c8` plugin / hook / MCP config | Static | `harness_config_or_hook_update` | **Yes** (`approve`/`apply`) | `checkout`: `.mcp.json`, `.codex/hooks.json`, `.codex/config.toml` | Always `high` (`_ALWAYS_HIGH_COMPONENTS` + `outside_guidance_block=True`) | `SIGNER_CHANNELS` only; `terminal` forbidden | `DEC-SP6-P01`, `DEC-SP6-P03` |

### Why `c6` Text-Only `project` Bypasses ChangeProposal While `c6` Script Requires `skill_activate` & Never Targets Skill Dirs (Q25)

1. **Q25 static harness skill directory ban (§8.11, §20#92):** Harnesses auto-load files from `.claude/skills`, `.codex/skills`, `.agents/skills`, `.gemini/skills`, `.gemini/antigravity/skills`, and `.gemini/config/skills` directly from disk, bypassing Brain's pin, quarantine, revocation, and MCP Delivery controls. Therefore Brain **never** writes, modifies, or deletes files in harness skill directories. Any proposal request targeting those paths (or `.git`, `data_root`, user home skill dirs, traversal/UNC/ADS spellings) is rejected **before reaching the approval gate** via `superbrain.core.proposals.assert_not_skill_or_internal_target`.
2. **Text-only `project`-scope `c6`:** Restricted to the originating repository (`scope=project`), labeled `agent_reported` + unpromoted, marked as data (not instructions), stripped by the privacy filter, and served only dynamically through `prepare_task` -> `get_artifact`. It introduces zero executable surface and zero static harness edits, so §8.7 allows immediate repo-local serving without a `ChangeProposal`.
3. **Script/executable/indirect-command `c6`:** Even at `project` scope, any script, executable, or indirect command reference creates execution risk if served to an agent. Thus §8.6 holds the revision in `pending_approval` (invisible to `prepare_task`, `search_knowledge`, `get_artifact`, and `adopt`) and requires a `HIGH`-risk `skill_activate` `ChangeProposal` that transitions the store head atomically upon approval without creating any file in harness skill directories.

## 3. Evidence, Risk, Matrix, Scope, Drift & Apply Binding Rules

- **Strict matrix, channel & scope enforcement:** Every request is validated against `COMPONENT_ELIGIBILITY_MATRIX` / `ELIGIBILITY_MATRIX_SPECS` on `(component, channel, signal, scope)`. Static components (`c1`, `c2`, `c4`-static, `c5`, `c7`, `c8`) require `ProposalScope.CHECKOUT` and non-empty targets; `c6` is strictly `DeliveryChannel.DYNAMIC`, forbids `ProposalScope.CHECKOUT`, requires `request.scope == skill.target_scope`, and enforces `C6_SIGNAL_SCOPES` (`skill_activate` in `project`/`owner`; `skill_promote_to_owner` in `owner`; `skill_publish_to_public` in `public`).
- **Bypass hardening (`c3`, dynamic `c4`, text-only `project` `c6`):** Dynamic bypasses forbid static filesystem targets or conflicting `SkillRevisionSpec`, enforce active `manual_submission` (plus `post_session_review` / `automatic_capture` when triggered via review or capture), and run owner/repo/quarantine/status verification (`verify_evidence_for_request`).
- **Owner/public `c6` scope hygiene & `skill_scope` binding (§8.6, §8.7, §20#85):** Both `SKILL_PROMOTE` and `SKILL_PUBLISH` (as well as any `owner`/`public` scope activation, even when scripted) strictly preserve their distinct `ApprovalAction` and enforce `project_content_clean=True`. Every `c6` `ApprovalMessage` binds a server-computed `skill_scope` entry (`RESERVED_SKILL_SCOPE_DIGEST_NAME`) inside `resource_digests` (rejecting any caller-supplied `"skill_scope"` digest), preventing `project` vs `owner` replay.
- **Server-assigned evidence source (§8.2, §20#11):** `EvidenceChannel.SUBMIT_EPISODE` always maps to `agent_reported` even if the client claims `tool_observed`. Self-report-only evidence fails regardless of repetition count (`1x` or `5x`). `tool_observed` requires `source_verification="verified_host"` and a `native_host_receipt_id`. Proof deduplication keys on `(task_id, session_ref, proof_digest)`.
- **Server risk classification (§11.3, §20#19):** `classify_proposal_risk` and `effective_risk` unconditionally ignore `client_risk_hint`.
- **Policy & target drift invalidation (fail closed):** Between `generate -> approve` and `approve -> apply`, any drift in `risk_policy_version`, `trust_generation`, `restore_epoch`, or `repo_flags` invalidates the pending/approved proposal and sets `requires_regeneration=True`. When `invalidate_on_any_repo_flag_change=False` (`DEC-SP6-P03` alternative mode), disabling `manual_submission`, `post_session_review` (on review-originated proposals), or `automatic_capture` (on capture-backed proposals) still invalidates fail closed. Target drift checks reject missing snapshots, `target_is_link` or `parent_is_link`, parent/file physical identity changes (even with identical bytes), file/slice digest drift, missing `live.skill_head_ref`, and missing/empty/mutated `live.skill_resource_digests`. Live `Layer2State` degradation (`verified -> unknown`) immediately disables `terminal` at approval time.
- **Full Phase-3 `apply` approval binding:** `_matches_approval_message` binds `store_id`, `owner_id`, `trust_generation`, `action` (`APPLY` on static targets, `record.approval_action` on `c6`), `subject_id`, `subject_revision`, `risk_level`, `risk_policy_version`, `resource_digests`, `target_files`, and `recovery_scope` (`CONTINUE`/`CONTINUE_OR_ROLLBACK` on static; `NONE` on `c6`), plus optional expiry/nonce replay checks and active `trust_generation`-matched recovery grant validation.

## 4. Open §19 Policy Decisions

| ID | Decision | Deadline | Default in SP6 Oracle | Options |
|---|---|---|---|---|
| `DEC-SP6-P01` | Minimum independent observations for auto-generation | SP6 (§19) | `2` independent `(task_id, session_ref, proof_digest)` proofs | `2` uniform; `2` for `c1`/`c4` & `3` for `c2`/`c5`/`c7`/`c8`; per-repo configurable |
| `DEC-SP6-P02` | `user_confirmed` receipts for `c1`/`c4` preference guidance without `tool_observed` | SP6 (§8.2, §19) | Allowed for `ClaimType.PREFERENCE` on `c1`/`c4` only; forbidden for `technical` or `c2`/`c5`/`c7`/`c8` | Allow `c1`/`c4` preference; require `tool_observed` everywhere |
| `DEC-SP6-P03` | Repo policy flag drift invalidation granularity | SP6 (§14.2, §19) | Any change to `repo_flags` or `post_session_review` invalidates pending proposals | Invalidate on any flag drift; invalidate only on signal/lineage-linked flags |
| `DEC-SP6-P04` | Pending auto-generated proposal TTL and deduplication key | SP6 (§19) | Deduplicate by `(repo_id, component, target/slice)`; no silent auto-expiry in oracle | Deduplicate + 14d TTL; keep latest draft only |
| `DEC-SP6-P05` | Layer-2 `terminal` eligibility for empty or non-shell harness sets | SP6 (§11.3, §19) | Require `>=1` shell harness AND all shell harnesses `Layer2State.VERIFIED` | All shell harnesses `VERIFIED (>=1)`; all registered harnesses `VERIFIED` |
| `DEC-SP6-P06` | Auto-generation daily cap & queue priority vs §8.10 review | SP6 (§8.7, §8.10, §19) | Prioritize reused-skill / high-evidence items ahead of cold drafts | Shared daily cap with `post_session_review`; separate proposal quota |

## 5. Positive / Negative Test Twins

| Negative Case | Positive Twin | Invariant Protected |
|---|---|---|
| `neg_c2_high_risk_terminal_rejected` | `pos_c2_high_risk_ignores_client_low_hint` & `pos_c1_low_risk_terminal_l2_verified` | High-risk proposals forbid `terminal` even when Layer-2 is `verified`; `low` risk allows `terminal` |
| `neg_missing_evidence`, `neg_self_report_only_repeated_5x_spoofed_source`, `neg_duplicate_independence_key_below_threshold` | `pos_c1_low_risk_terminal_l2_verified`, `pos_c4_low_risk_generate_only_checkout_unchanged` | Require `>=2` independent server-verified proofs; self-report & duplicate keys never suffice |
| `neg_unverified_capture_evidence`, `neg_quarantined_evidence_rejected`, `neg_cross_repo_evidence_rejected` | `pos_c2_high_risk_ignores_client_low_hint` | Unverified capture, quarantined artifacts, and cross-repo evidence are rejected |
| `neg_user_confirmed_technical_c2_rejected` | `pos_user_confirmed_preference_c1` | `user_confirmed` allowed only for `c1`/`c4` preference guidance, never technical guardrails |
| `neg_c6_promote_project_content_unclean`, `neg_c6_promote_owner_script_unclean`, `neg_c6_publish_public_unclean` | `pos_c6_promote_owner_text_only_low_risk`, `pos_c6_promote_owner_script_high_risk`, `pos_c6_publish_public_clean_high_risk` | Owner promotion & public publish keep exact actions/risks and enforce `project_content_clean` (§8.7, §20#85) |
| `neg_c6_checkout_scope_rejected`, `neg_c6_skill_scope_mismatch`, `neg_c1_static_owner_scope_rejected` | `pos_c6_script_skill_activate_ignores_client_low`, `pos_c1_low_risk_terminal_l2_verified` | Scope & `(component, channel, signal)` alignment enforced fail closed |
| `neg_c3_bypass_with_static_target_rejected`, `neg_c3_bypass_quarantined_evidence_rejected`, `neg_c6_project_bypass_*` | `pos_c3_dynamic_lesson_bypasses_proposal`, `pos_c6_project_text_only_bypasses_proposal` | Dynamic bypasses forbid static targets and enforce repo flags + evidence verification |
| `neg_c2_wrong_signal_for_component_rejected`, `neg_c1_dynamic_override_rejected`, `neg_c6_static_override_q25_rejected` | `pos_c2_high_risk_ignores_client_low_hint`, `pos_c1_low_risk_terminal_l2_verified`, `pos_c6_script_skill_activate_ignores_client_low` | Strict matrix & channel enforcement prevents signal/channel smuggling |
| `neg_policy_drift_risk_policy_version`, `neg_policy_drift_repo_flags_*`, `neg_policy_drift_trust_generation`, `neg_policy_drift_restore_epoch`, `neg_apply_phase_trust_generation_drift` | `pos_stable_policy_and_target_approve_apply` | Policy version, repo flags, trust generation, and restore epoch drift invalidate pending/approved proposals |
| `neg_non_strict_flag_drift_post_session_review_off`, `neg_non_strict_flag_drift_automatic_capture_off` | `pos_non_strict_flag_drift_indexing_off_allowed` | Even when `invalidate_on_any_repo_flag_change=False`, lineage-linked `post_session_review` and `automatic_capture` stay enforced |
| `neg_layer2_degraded_terminal_rejected` | `pos_layer2_degraded_ssh_key_still_accepted` | Live Layer-2 degradation blocks `terminal` without blocking signer channels |
| `neg_target_drift_file_digest_changed`, `neg_target_drift_physical_id_changed_same_bytes`, `neg_target_drift_parent_symlink_or_junction`, `neg_target_drift_target_symlink`, `neg_target_drift_managed_slice_modified`, `neg_target_drift_c6_skill_head_*`, `neg_target_drift_c6_skill_resources_*`, `neg_target_drift_c6_resource_quarantined` | `pos_stable_policy_and_target_approve_apply` | Target content, physical identity (same bytes), parent/target symlinks, managed slices, skill heads, and skill resource digests are re-checked fail-closed before approve and apply |
| `neg_q25_c6_claude_skills_dir_rejected_pre_approval`, `neg_q25_codex_skills_traversal_rejected_pre_approval`, `neg_q25_agents_and_gemini_and_git_rejected_pre_approval` | `pos_stable_policy_and_target_approve_apply`, `pos_c6_script_skill_activate_ignores_client_low` | Q25 skill/internal dirs rejected pre-approval; valid static files and `c6` store-only `skill_activate` succeed |

## 6. Eleven-Lens Self-Check

| # | Lens | Status | Concrete Check in Stream D |
|---|---|---|---|
| 1 | Crash between two durable steps | `holds` | Strict 3-phase separation (`generate -> approve -> apply`); `generate` & `approve` perform zero checkout writes; static `apply` delegates to `ApplyJournal` + `ApplyTurnIntent` (§11.2); absent targets carry `base_present=False`. |
| 2 | Restore, rollback & migration rewind | `holds` | `PolicySnapshot` pins both `trust_generation` and `restore_epoch`; `c6` refs pin 4-tuple `(skill_id, revision_epoch, revision, digest)` never bare `revision`; restore epoch drift invalidates pending proposals (`neg_policy_drift_restore_epoch`). |
| 3 | Old binaries, old data, version fences | `holds` | `risk_policy_version` checked against `SUPPORTED_RISK_POLICY_VERSIONS` at `generate`, `approve`, and `apply`; unknown higher versions (`risk_policy_version=2`) fail closed (`UNSUPPORTED_VERSION`). |
| 4 | Every path to the same invariant | `holds` | Q25 path validation, matrix `(component, channel, signal, scope)` checks, bypass evidence/policy gates, `project_content_clean`, drift checks, and full `_matches_approval_message` field binding apply uniformly across static and `c6` paths. |
| 5 | Concurrency, shutdown & cutoffs | `holds` | Pure deterministic domain evaluation; zero locks/threads/sleeps; resource & target lists bounded (`<= 1024`) failing closed at limit + 1. |
| 6 | Authority, identity & scope | `holds` | Server ignores `client_risk_hint` and `client_claimed_source`; evidence enforces `(owner_id, repo_id)`; `c6` binds `skill_scope` digest in `resource_digests` (`project` vs `owner` non-replayable); `_matches_approval_message` verifies all bound §11.3 fields at `approve` and `apply`. |
| 7 | Fail closed at limits and unknown | `holds` | Empty/unknown `connected_harnesses`, `Layer2State.UNKNOWN`, unverified capture, quarantined/expired/redacted evidence, missing live `skill_head_ref`, empty `live.skill_resource_digests`, unsupported `risk_policy_version`, and `>1024` resources/targets all fail closed. |
| 8 | What actually left, and to whom | `holds` | Error reasons are static allowlisted codes (zero raw input/path/exception leakage); both `c6` promotion and public publish enforce `project_content_clean=True` and exclude evidence refs (§8.7, §14.2). |
| 9 | The world outside the daemon | `holds` | Targets pin `(target_root, normalized_rel_path, parent_physical_id, base_physical_id, base_digest, managed_slice_digest)`; identical-byte inode swaps and parent/target symlinks (`target_is_link`, `parent_is_link`) are rejected; `generate`-only cases verified on disk with `digest_tree`. |
| 10 | Evidence & oracles | `holds` | Every negative case has a positive twin; tests assert exact outcomes, error codes, reasons, canonical JSON, real `ReviewApplyService` / `digest_tree` parity, full static & `c6` `apply_approval` field tampering resistance, and `skill_scope` replay rejection. |
| 11 | Document agrees with itself | `holds` | Spec pin (`spec_path`, `spec_sha256`, `base_commit`), all 12 matrix rows (`ELIGIBILITY_MATRIX_SPECS` == `COMPONENT_ELIGIBILITY_MATRIX` 1-for-1), 6 §19 decisions, and all positive/negative twins are cross-verified programmatically across doc, domain, DTOs, and JSON fixtures. |
