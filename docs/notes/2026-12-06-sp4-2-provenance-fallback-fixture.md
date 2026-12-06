# SP4-2 Provenance, Outbound Projection & Fallback Fixture Suite

**Date:** 2026-12-06  
**Baseline:** `33f017fa52f22673f348721e69ae182412123326` (`33f017f`)  
**Scope:** Explicitly scoped as **`fixture`** (`FIXTURE_SCOPE_LABEL = "fixture"`) until SP3 skill store/usage/pin APIs and SP4-1/SP4-3 daemon orchestration integrate.  
**O9 Receipt Trust Boundary (`#25` M3):** `verify_review_profile_receipt` mirrors `review_profile.py` on unkeyed `ReviewHostReceipt` (`src/superbrain/ports/skill_review.py`); SP4-1/SP4-3 runtime must pass `host_receipt` exclusively from the trusted root-owned policy store and supply a finite positive `max_receipt_age_s`.  
**Specification sources:**
- `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md` (§7.2, §7.4, §8.10, §14.2, §20 cases 88–89, 98)
- `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md` (§3 proposals #1–#4, §4 O9 profiles)
- Coordinator Stream B SP4-2 plan anchors (`#2`, `#28`; note `docs/superpowers/plans/2026-12-05-sp4-review-promotion.md` is not present on baseline `33f017f`)

---

## 1. Owned Deliverables

1. `src/superbrain/domain/improvement/__init__.py` — package re-exports (65 lines).
2. `src/superbrain/domain/improvement/_review_models.py` — pure `domain`-layer constants, enums, and value objects extracted per `#28` approval (364 lines; imports only stdlib, `superbrain.core`, and `superbrain.ports`).
3. `src/superbrain/domain/improvement/review_input.py` — pure `domain`-layer provenance selection, canonical outbound projection, O9 host receipt verification, live pre-send/retry gate, and fallback builder (580 lines `<= 600`; re-exports all 28 public symbols cleanly).
4. `tests/support/sp4_review_input_fixtures.py` — synthetic datasets, requirement-literal outbound oracle (`expected_outbound_bytes`), mutable `FakePolicyStore` (with `unfiltered_approval_override` and `lineage_override`), and `FakeSendPointRunner` (820 lines).
5. `tests/integration/test_sp4_review_input.py` — 10 integration fixture tests covering Datasets 1–3, exclusion matrix + positive twins, drift/retry rechecks, `ModelExchangeProof` segment/profile binding (`F1`), unshadowed discard/authority/lineage-ACL guards (`F2`), Round-2 `M1`–`M5`, and Stage-2 `#25` `F1`–`F6` + `M1`–`M3` invariants (1429 lines).
6. `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` — this handoff note + 3-part fix notes (`#14`, `#25`).

---

## 2. Outbound Canonical Projection, Window Digest Contract & Internal-Only Metadata

Outbound bytes use `superbrain.core.canonical.canonical_json` (`REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"`, `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, bounded by `MAX_REVIEW_OUTBOUND_BYTES = 32768`). Each item projects **only** `{"content_kind", "summary_kind", "content"}`.

**Fallback `source_window_digest` definition (`#14` M1 & `#25` M1):**
- **Pre-job block / zero eligible items** (`gate_reason is not None` before selection, or `not selected` in `prepare_review_job`): `fail_with_prelim` calls `_readable_binding_refs` **once per call**, computing both `window_digest` (`p_digest`) and `fallback.material_refs` from that single `prelim` tuple so a changing `policy_view` cannot diverge between digest and refs. When all readable items in a binding are eligible (e.g., Dataset 1), pre-job fail and post-selection fail emit the exact same `source_window_digest`.
- **Post-selection** (`input_too_large`, `PreparedReviewJob`, and all `recheck_before_send` / retry failures): `window_digest` pins the job's selected eligible `source_refs` (`meta.window_digest`), while `fallback_pool` on `PreparedReviewJob` (`#14` M2) preserves all ordered candidates so `recheck_before_send` / `execute_prepared_review` dynamically re-check readable unselected binding items even when `fallback_candidates` is omitted. `recheck_before_send` verifies exact projection equality (`_build_outbound_payload` + serialized item bytes equality against `job.outbound_payload` and `window_digest`, raising `BrainError(INVALID_INPUT)` on mismatch).

**Internal-only metadata pinned in `ReviewJobInternalMetadata` / `SkillReviewFallback` and forbidden from outbound `summary_kind` & `content`:**
- Identifiers & bindings: `job_id`, `owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`, `raw_session_id`, `principal_id`, `machine_id`
- Provenance pointers & receipts: `source_refs` (`ObjectRef`), `lineage` (`LineageRef` set), `internal_receipt_ids` (`served-rcpt-*`, `read-ack-*`, `rcpt-*`), `segment_id` (`seg-*`), `completed_model_call_id` (`mcall-*`), `registered_observer_channels`, `host_receipt.{receipt_id, observer_channel_id, receipt_digest}`, `window_digest`, plus all pool/sibling items' provenance tokens (`#25` F3)
- Key/token sanitization (`#14` M3 & `#25` F3): `_content_carries_internal_ref` scans `item.summary_kind` against `FORBIDDEN_OUTBOUND_CONTENT_KEYS` and token matches using `_live_internal_tokens(live, pool)` at both `prepare_review_job` and `recheck_before_send`, plus all nested dict keys/strings inside `item.content` (`DERIVED_FIELD_CARRYING_REF`).

### Dataset Summary (Exact Bytes & Runner Invocation Counts)

| Dataset / Scenario | Runner Invocations | Outbound Bytes / Digest | Exclusions / Result |
|---|---:|---|---|
| **Dataset 1** (`build_dataset_1_resend`): `turn-1` + `obs-2` to exact verified `RecipientProfile` | `1` (positive); `0` (different account unapproved); `0` (`local_only` / forged exposure) | **382 bytes** (`sha256:34f6718dd341b87feb5a1894e70d9a9919acecb3ebaebe8310a7da4b4de6feb5`), `window_digest = sha256:1834aad801d4d3c8e54d323b4603c83bed923961a523957d341f907477f19acf`<br>`{"items":[{"content":{"role":"user","text":"Always run uv run --locked pytest before reporting."},"content_kind":"filtered_turn","summary_kind":"user_correction"},{"content":{"command":"uv run --locked pytest -q","exit_code":0},"content_kind":"observed_handoff_item","summary_kind":"command_exit"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | `[]` on happy path; `RECIPIENT_MISMATCH_UNAPPROVED` on account change (`no_eligible_recipient`); `LOCAL_ONLY_EXPOSURE` + `UNKNOWN_EXPOSURE` on local/forged exposure |
| **Dataset 2** (`build_dataset_2_new_recipient`): OpenRouter primary -> approved Anthropic secondary | `1` (approved exact target); `0` (wrong-repo / wrong-account / expired at `now == expires_at` or `-1s`) | **235 bytes** (`sha256:dc9acd689106cb6c6d8b5c1bcd1ef4edb8b124af90e7c42d51d1ed2a0fb1705a`), `window_digest = sha256:89e2aaa677a14d3972fda8a18109ae5331412ab137b67914c2c68c0f4e0b9f4d`<br>`{"items":[{"content":{"role":"user","text":"Pin revision_epoch in SkillRef lookups."},"content_kind":"filtered_turn","summary_kind":"user_correction"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | `('blocked-egress-item', 'forbidden_lineage_source')`; extra negative twins reject `incomplete-src` (`incomplete_source_profile`) and `unknown-lineage` (`forbidden_lineage_source`) |
| **Dataset 3** (`build_dataset_3_missing_target_or_zero_eligible`): `unknown` target provider/account + local capture | `0` | N/A (blocked at `prepare_review_job`) | `blocked_reason = "profile_unverified"`, `window_digest = sha256:73d9f374077a2afaf7558a21523b1b8fb7c27c7b238752bf39aef78b45b65b37`, `material_refs = (src-local-material-01,)` (excludes `foreign-task-01`) |
| **Exclusion Matrix (unapproved)** (`build_exclusion_matrix_dataset`) | `1` (positive twin sends alongside 10 exclusions) | **395 bytes** (`sha256:37f37f78a10fe0f7ada5c69d4527660871e41e2498c8646d40d6fa8f1bddb30d`), `window_digest = sha256:22c4c10bf3ed818d0d28e4d0c0725bdb96f18d1e9117aca39212fa56ae5f703c` (pre-job blocked `window_digest = sha256:c014de5263e847d84a0a79937786a19e693771992ecc1761a638bc0224481273`) | 10 excluded items (see §3); zero `FORBIDDEN_*` markers leaked |
| **Exclusion Matrix (same data + exact `NewRecipientApproval`)** | `2` (cumulative; sends 3 items) | **507 bytes** (`sha256:6c1f446e109d04cae89493e8339d0921d74e724496a926df1f396f9defb3e103`), `window_digest = sha256:0027450e729e80e6df229e599828ebbad7c602a9339ff88d32e9a174e2dc18b9` | `excl-account-switch` promoted via `APPROVED_NEW_RECIPIENT`; `excl-egress-off-switch` switches to `forbidden_lineage_source`; 8 other exclusions unchanged |

---

## 3. Per-Item Exclusion Matrix (`build_exclusion_matrix_dataset`)

| Item ID | Condition Tested | Deterministic `ExclusionReason` | With Target Approval |
|---|---|---|---|
| `valid-turn` | `FILTERED_TURN`, `model_io` completed, exact target | Selected (`RESEND`) | Selected (`RESEND`) |
| `valid-obs` | `OBSERVED_HANDOFF_ITEM`, `model_io` completed, exact target | Selected (`RESEND`) | Selected (`RESEND`) |
| `excl-cross-session` | Session A event mixed into Session B window on same `task_id` | `cross_session_event` | `cross_session_event` |
| `excl-account-switch` | Same harness/provider, different `account_digest`, valid lineage | `recipient_mismatch_unapproved` | Selected (`APPROVED_NEW_RECIPIENT`) |
| `excl-egress-off-switch` | Different `account_digest` + `LineageRef` to `repo-private-egress-off` | `recipient_mismatch_unapproved` | `forbidden_lineage_source` |
| `excl-digest-mismatch` | `source_ref.digest != canonical digest(content)` | `digest_mismatch` | `digest_mismatch` |
| `excl-local-only` | `channel_kind="local_capture"`, `ExposureEvidence.LOCAL_ONLY` | `local_only_exposure` | `local_only_exposure` |
| `excl-unknown-send` | `completed=False`, `ExposureEvidence.UNKNOWN` | `unknown_exposure` | `unknown_exposure` |
| `excl-brain-patch` | `ReviewSourceKind.HANDOFF_AGENT_PATCH` | `brain_only_handoff_patch` | `brain_only_handoff_patch` |
| `excl-derived-ref` | `ReviewSourceKind.DERIVED_FIELD` + `source_ref` dict key | `derived_field_carrying_ref` | `derived_field_carrying_ref` |
| `excl-smuggled-ref` | `FILTERED_TURN` smuggling `"lineage"` key in `content` | `derived_field_carrying_ref` | `derived_field_carrying_ref` |
| `excl-after-last-call` | `sequence=13 > 12` & `recorded_at > 09:40:00Z` | `after_last_verified_model_call` | `after_last_verified_model_call` |

---

## 4. Pre-Send / Retry Recheck & Fallback Matrix (`test_runner_drift_before_send_does_not_spawn` & F1/F2 Tests)

All mutations between `prepare_review_job` and `execute_prepared_review` / `recheck_before_send` produce **0 runner invocations**:

| Live Mutation / Condition | `invoked` | `discarded` | Fallback Reason / Blocked Reason | `material_refs` / Outcome Contract |
|---|---:|---:|---|---|
| Profile config digest drift (`pinned_fingerprint` mismatch) | `False` | `False` | `profile_unverified` | Readable refs `(obs-2, turn-1, turn-extra-readable)` (excludes foreign binding); default `fallback_pool` retains readable local items (`M2`) |
| `ReviewReceiptKind.FIXTURE` receipt passed live | `False` | `False` | `profile_unverified` | Readable refs in exact binding |
| Read ACL revoked on `obs-2` (or on `LineageRef` source) | `False` | `False` | `source_unavailable` (`READ_ACL_DENIED` at prepare) | Excludes ACL-denied ref, keeps still-readable refs |
| Digest quarantined on `turn-1` / holder tombstoned on `obs-2` | `False` | `False` | `source_unavailable` | Excludes quarantined/tombstoned ref |
| `post_session_review_enabled = False` | `False` | `False` | `post_session_review_disabled` | Readable refs in exact binding |
| `manual_submission_enabled = False` (live store or fallback builder arg) or store missing/mismatched `owner_id` | `False` | `False` | `blocked_by_policy` | `material_refs is None`; `"material_refs" not in fallback.to_dict()`; `requires_agent_submission is False` (`#25` F5) |
| `agent_submitted_skill`, `review_success_marker_set`, `history_unknown_marker_set`, `has_review_material=False`, `session_record` binding/principal mismatch | `False` | `True` | `agent_already_submitted_skill` / `review_success_marker_set` / `skill_review_history_unknown` / `no_review_material` / `binding_mismatch` | `fallback is None` |
| Retry after attempt 1 (`exit_code=1`): approval revoked, approval store returns wrong owner/repo, `provider_egress_enabled=False`, cross-owner/missing lineage `RepoPolicy`, or `ModelExchangeProof` segment/recipient mismatch | `1` then `False` | `False` | `source_unavailable` | Retry spawn blocked (`invocation_count == 1`); tampered `outbound_payload` raises `BrainError(INVALID_INPUT)` (`#25` F1) |
| `session_record.state == SessionState.ACTIVE` / `quota_remaining is None or <= 0` / `accounting_locked = True` / payload `> 32 KiB` | `False` | `True` (active) / `False` | `session_still_active` / `quota_exhausted` / `accounting_locked` / `input_too_large` | Exact reason & 0 invocations (`quota_remaining=None` fails closed per SP4-0 §3 #4 / `#25` F4) |

---

## 5. Verification & Mutation Receipts (After Final Edit)

1. **Strict TDD RED receipts:**
   - Initial baseline before creating `src/superbrain/domain/improvement/`: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `EXIT_CODE=2` (`ModuleNotFoundError: No module named 'superbrain.domain.improvement'`, `1 error in 1.44s`).
   - Round-2 RED (`#14` `M3`/`M5`): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 7 passed in 0.29s`.
   - Stage-2 RED (`#25` `F1`–`F6`, `M1`–`M2` before `_review_models.py` / `review_input.py` patch): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `2 failed, 8 passed in 0.39s`.
2. **Static & Architecture Gates (after final code & test edit):**
   - `src/` line counts: `__init__.py` = `65`, `_review_models.py` = `364`, `review_input.py` = `580` (all `<= 600` architecture limit).
   - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!`
   - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 572 source files`
   - `.venv\Scripts\lint-imports.exe` -> `Analyzed 279 files, 1888 dependencies. Contracts: 2 kept, 0 broken.`
3. **Python 3.14.3 GREEN (`.venv`, `superbrain.__file__` in workspace `src\superbrain\__init__.py`):**
   - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_input.py` -> `19 passed in 3.36s`.
4. **Python 3.11.9 GREEN (`venv311` with `PYTHONPATH=<ws>\src;<ws>`):**
   - `superbrain.__file__` resolved to `<ws>\src\superbrain\__init__.py` -> `19 passed in 3.17s`.
5. **Isolated Temp-Copy Behavioral Mutation Kills (`22/22 KILLED + 3 retry-only kills`):**
   - `drop_session_filter`: killed (`1 failed, 9 passed in 0.42s`)
   - `drop_account_identity_check`: killed (`5 failed, 5 passed in 0.56s`)
   - `drop_lineage_egress_check`: killed (`3 failed, 7 passed in 0.33s`)
   - `leak_material_refs_under_manual_disabled`: killed (`3 failed, 7 passed in 0.46s`)
   - `drop_pre_send_source_recheck`: killed (`5 failed, 5 passed in 0.53s`)
   - `drop_mx_segment_binding`: killed (`1 failed, 9 passed in 0.43s`) + `retry_only_drop_mx_segment_binding` (`exit=1`)
   - `drop_mx_recipient_binding`: killed (`1 failed, 9 passed in 0.43s`) + `retry_only_drop_mx_recipient_binding` (`exit=1`)
   - `drop_has_review_material`: killed (`1 failed, 9 passed in 0.42s`)
   - `drop_history_unknown`: killed (`1 failed, 9 passed in 0.48s`)
   - `drop_session_record_binding`: killed (`1 failed, 9 passed in 0.36s`)
   - `drop_approval_owner_repo`: killed (`1 failed, 9 passed in 0.32s`)
   - `drop_lineage_owner_match`: killed (`2 failed, 8 passed in 0.35s`) + `retry_only_drop_lineage_owner_match` (`exit=1`)
   - `drop_lineage_acl`: killed (`1 failed, 9 passed in 0.40s`)
   - `drop_summary_kind_scan`: killed (`2 failed, 8 passed in 0.39s`)
   - `drop_resend_unknown_lineage`: killed (`2 failed, 8 passed in 0.40s`)
   - `drop_pre_send_payload_projection_check` (`#25` F1): killed (`1 failed, 9 passed in 0.62s`)
   - `drop_own_repo_in_lineage_check` (`#25` F2): killed (`1 failed, 9 passed in 0.52s`)
   - `drop_resend_lineage_policy_check` (`#25` F2): killed (`1 failed, 9 passed in 0.54s`)
   - `drop_live_and_sibling_tokens` (`#25` F3): killed (`1 failed, 9 passed in 0.63s`)
   - `allow_none_quota_remaining` (`#25` F4): killed (`1 failed, 9 passed in 0.65s`)
   - `trust_caller_manual_flag_in_fallback` (`#25` F5): killed (`1 failed, 9 passed in 0.61s`)
   - `double_read_prelim_in_prepare` (`#25` M1): killed (`1 failed, 9 passed in 0.51s`)

---

## 6. Overall 11-Lens Check (`skills/review-lens/SKILL.md`)

| Lens | Status | Check / Rationale |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain selection and in-memory fixture fakes without multi-step persistence; idempotency/discard flags, single-pass `prelim` read, and `window_digest`/`outbound_payload` integrity are enforced on every gate call. |
| 2. Restore, rollback and migration rewind state | `holds` | Rewound/revoked/expired (`now >= expires_at`) approvals, missing/cross-owner lineage `RepoPolicy`, `history_unknown_marker_set`, drifted `pinned_fingerprint`, and reopened/active `SessionRecord.state` fail closed on prepare and live retry with 0 spawns. |
| 3. Old binaries, old data, version fences | `holds` | `verify_review_profile_receipt` pins `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, `ReviewReceiptKind.NATIVE`, digest verification, and `window_digest` `schema_version = 1`; `recheck_before_send` pins exact `outbound_payload` projection equality (`schema_version`, `prompt_version`, `items`, `canonical_bytes`, `payload_digest`). |
| 4. Every path to the same invariant | `fixed here` | `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` share `_check_live_execution_gates`, `_evaluate_candidate`, `_lineage_policies_valid`, `_build_outbound_payload`, `_build_fallback_from_refs`, `_live_internal_tokens`, and `_pool`; `build_skill_review_fallback` enforces `_manual_allowed_for`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Enforces sequence/UTC cutoffs, UTC `max_age_s` + future skew bounds, `expires_at <= now`, `quota_remaining is None or <= 0`, `accounting_locked`, and single-pass `_readable_binding_refs` in `prepare_review_job`. |
| 6. Authority, identity and scope | `fixed here` | Pins 4-tuple binding, `SessionRecord`, full `RecipientProfile.segment_key()`, `NewRecipientApproval` `(owner_id, repo_id)`, `(item.owner_id, item.repo_id)` in `item.lineage` + live `RepoPolicy` owner/egress on both `RESEND` and `APPROVED_NEW_RECIPIENT`, direct fallback `policy_view` ownership/manual check, and documents `host_receipt` trust boundary. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects `quota_remaining=None`, unconfigured `RepoPolicy`, incomplete profiles, malformed `ModelExchangeProof`, `unknown_lineage`/missing own-repo lineage on both branches, and payloads `> 32 KiB`. |
| 8. What actually left, and to whom | `fixed here` | `recheck_before_send` compares `job.outbound_payload` and canonical item bytes directly against `_build_outbound_payload(job.selected_items)`; `_live_internal_tokens` bans live IDs (`owner_id`, `repo_id`, `principal_id`, `machine_id`, `host_receipt`) and all pool sibling tokens from `summary_kind` and `content`. |
| 9. The world outside the daemon | `not applicable` | Explicitly scoped as `fixture` (`FakeSendPointRunner`); no live OS subprocess is spawned here (covered by Stream A O9 hardening). |
| 10. Evidence and oracles | `fixed here` | Independent requirement-literal `expected_outbound_bytes` (`#25` M2), unshadowed retry tests (`#25` F6), Stage-2 RED (`2 failed`) -> GREEN (`19 passed`), and `22/22 + 3 retry-only` isolated behavioral mutants killed. |
| 11. The document agrees with itself | `fixed here` | Split `_review_models.py` (`364L`) + `review_input.py` (`580L <= 600`) per `#28`, reconciled all hashes/counts/line numbers, documented `host_receipt` + finite `max_receipt_age_s` contract, and recorded full 3-part fix notes for `#14` and `#25`. |

---

## 7. Round-1 Finding Remediation Notes (3-Part Fix Notes for `#14`)

### Finding F1 (`Important` — Lens 8 + Lens 10)
1. **Invariant:** An item counts as `sent_to_recipient` for `RESEND` or `APPROVED_NEW_RECIPIENT` only when its verified `ModelExchangeProof` is completed, bound to the item's own `segment_id`, complete, and equal to `source_segment.profile` across the full 4-tuple `segment_key()`.
2. **Sibling sweep:** Checked `_evaluate_candidate` (`mx is None or not mx.completed or mx.segment_id != seg.segment_id or not mx.recipient_profile.is_complete or mx.recipient_profile.segment_key() != seg.profile.segment_key()`), `prepare_review_job`, `recheck_before_send` (re-runs `_evaluate_candidate` on every selected item at send/retry), `execute_prepared_review`, and `build_skill_review_fallback` (intentionally excludes exposure checks because local manual fallback refs do not cross external send boundaries). Added `test_model_exchange_binding_checked_at_prepare_and_retry` with `sequence=6..9 <= 10` (avoiding `AFTER_LAST_VERIFIED_MODEL_CALL` shadowing) and positive twin at both prepare and retry, killing `drop_mx_segment_binding` and `drop_mx_recipient_binding`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain validation + fixture runner; retry re-evaluates `model_exchange` cleanly without persistent state. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-checking `model_exchange` at `recheck_before_send` prevents stale pre-restore jobs from re-sending misbound items. |
| 3. Old binaries, old data, version fences | `holds` | Rejects incomplete/corrupt `ModelExchangeProof` profiles fail-closed. |
| 4. Every path to the same invariant | `holds` | Both initial prepare and retry (`recheck_before_send`) enforce the exact same `model_exchange` binding check. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Negative cases use `sequence=6..9 <= 10` so they reach `UNKNOWN_EXPOSURE` rather than being shadowed by cutoff checks. |
| 6. Authority, identity and scope | `holds` | Binds proof `segment_id` and full 4-tuple `segment_key()` (`harness_id`, `provider_endpoint_digest`, `model_config_digest`, `account_digest`). |
| 7. Fail closed at limits and on the unknown | `holds` | Incomplete proof `recipient_profile` (`account_digest="unknown"`) fails closed with `UNKNOWN_EXPOSURE`. |
| 8. What actually left, and to whom | `holds` | Positive twin sends exact expected bytes while all 4 malformed proofs leave 0 bytes outbound and 0 spawns on retry. |
| 9. The world outside the daemon | `not applicable` | Fixture fake send-point runner only. |
| 10. Evidence and oracles | `fixed here` | Added `test_model_exchange_binding_checked_at_prepare_and_retry` + killed `drop_mx_segment_binding` and `drop_mx_recipient_binding`. |
| 11. The document agrees with itself | `holds` | §4 & §5 accurately record `F1` assertions and mutant kills. |

### Finding F2 (`Important` — Lens 10 + Lens 6 + Lens 11)
1. **Invariant:** Every send-authorizing, discard, authority, and per-lineage ACL/owner guard must be independently reachable and proven with an unshadowed test assertion (plus killed mutant) yielding its exact failure reason and zero runner spawns at both preparation and retry.
2. **Sibling sweep:** Checked `_check_live_execution_gates` (`has_review_material`, `history_unknown_marker_set`, `session_record` 4-field binding/principal check), `_check_new_recipient_lineage` (`appr` `(owner_id, repo_id)` recheck and per-lineage `rp.owner_id != r.owner_id`), `_source_access_error` (per-lineage `quarantined`, `tombstoned`, `expired`, and `has_read_acl`), `prepare_review_job`, `recheck_before_send`, and `FakePolicyStore.find_new_recipient_approval`. Added `unfiltered_approval_override` on `FakePolicyStore` and `test_discard_authority_and_lineage_acl_guards_unshadowed` testing `has_review_material=False`, `history_unknown_marker_set=True`, all 4 `SessionRecord` field mismatches, mismatched owner/repo `NewRecipientApproval`, cross-owner lineage `RepoPolicy` (with passing read ACL so `FORBIDDEN_LINEAGE_SOURCE` fires unshadowed), and denied `LineageRef` read ACL (with allowed primary ACL) at both prepare and retry alongside a positive twin. Killed 6/6 corresponding mutants (`drop_has_review_material`, `drop_history_unknown`, `drop_session_record_binding`, `drop_approval_owner_repo`, `drop_lineage_owner_match`, `drop_lineage_acl`).
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain gates and in-memory fixture store. |
| 2. Restore, rollback and migration rewind state | `holds` | `history_unknown_marker_set` discard and live policy/owner/ACL rechecks block post-restore retries with 0 spawns. |
| 3. Old binaries, old data, version fences | `holds` | Unfiltered store outputs cannot bypass domain approval `(owner_id, repo_id)` validation. |
| 4. Every path to the same invariant | `holds` | Tested identically at both `prepare_review_job` and `execute_prepared_review` / `recheck_before_send` retry. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `expires_at <= now` boundary added; all new items stay within sequence cutoff. |
| 6. Authority, identity and scope | `fixed here` | Verified `SessionRecord` binding/principal, approval `(owner_id, repo_id)`, lineage `RepoPolicy.owner_id`, and per-`LineageRef` ACL unshadowed. |
| 7. Fail closed at limits and on the unknown | `holds` | `history_unknown_marker_set=True` and `has_review_material=False` fail closed (`discarded=True`, 0 spawns). |
| 8. What actually left, and to whom | `holds` | Cross-owner and ACL-denied lineage items never enter outbound payload; positive twin sends expected bytes. |
| 9. The world outside the daemon | `not applicable` | Fixture store and fake runner only. |
| 10. Evidence and oracles | `fixed here` | Unshadowed `test_discard_authority_and_lineage_acl_guards_unshadowed` kills all 6 Reviewer-identified mutants + positive twin. |
| 11. The document agrees with itself | `fixed here` | §4, §5, and §6 match updated `17 passed` and `15/15` mutant evidence. |

### Minor M1 (`Lens 11` — Fallback `source_window_digest` consistency)
1. **Invariant:** For any window without an active selected job, fallback `source_window_digest` must pin the exact canonical digest of readable binding refs (`material_refs`), never tampered/forbidden refs; once a job window of eligible refs is selected, all downstream send/retry/oversize fallbacks pin that selected job's `meta.window_digest`.
2. **Sibling sweep:** Extracted `_readable_binding_refs` shared between `build_skill_review_fallback` and `prepare_review_job` (`prelim`), checked `recheck_before_send`, `execute_prepared_review`, and added assertions in `test_summary_kind_resend_lineage_default_pool_and_digest_consistency`.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure digest helper; pins deterministic `ObjectRef` tuple. |
| 2. Restore, rollback and migration rewind state | `holds` | Digest binds exact ordered `ObjectRef`s (kind, id, revision, digest). |
| 3. Old binaries, old data, version fences | `holds` | `REVIEW_WINDOW_DIGEST_SCHEMA_VERSION = 1` pinned in canonical JSON. |
| 4. Every path to the same invariant | `fixed here` | `_readable_binding_refs` shared by `prepare_review_job` pre-job path and `build_skill_review_fallback`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Deterministic sort `(sequence, source_ref.id, item_id)` ensures stable window digest. |
| 6. Authority, identity and scope | `holds` | Excludes wrong-binding, cross-session, and ACL-denied items from `prelim` window digest. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes mismatched digests and `HANDOFF_AGENT_PATCH`/`DERIVED_FIELD` from readable window digest. |
| 8. What actually left, and to whom | `holds` | Pre-job fallback digest exposes no tampered or foreign refs. |
| 9. The world outside the daemon | `not applicable` | Pure digest computation. |
| 10. Evidence and oracles | `fixed here` | Verified identical digest across Dataset 1 prepare-fail and send-fail, and Exclusion Matrix pre-job `material_refs` digest equality. |
| 11. The document agrees with itself | `fixed here` | Explicitly documented in §2 and `prepare_review_job` docstring. |

### Minor M2 (`Lens 4` — Default `fallback_pool` in `recheck_before_send` / `execute_prepared_review`)
1. **Invariant:** When a caller omits `fallback_candidates` during `recheck_before_send` or `execute_prepared_review`, fallback `material_refs` must still reflect every currently readable item from the job's full prepared candidate pool rather than shrinking to only selected outbound items.
2. **Sibling sweep:** Added `fallback_pool: tuple[ReviewCandidateItem, ...] = ()` to `PreparedReviewJob`, populated it in `prepare_review_job`, added shared `_pool(job, override)` used by both `recheck_before_send` and `execute_prepared_review`, checked `build_skill_review_fallback`, and tested default `fallback_candidates=None` preserving readable `local_only` items alongside selected items.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory job value object (`PreparedReviewJob.fallback_pool`). |
| 2. Restore, rollback and migration rewind state | `holds` | `recheck_before_send` re-evaluates live ACL/quarantine/tombstone on every item in `fallback_pool`. |
| 3. Old binaries, old data, version fences | `holds` | Default `fallback_pool = ()` keeps backward compatibility with manual `PreparedReviewJob(...)` construction. |
| 4. Every path to the same invariant | `fixed here` | Both `recheck_before_send` and post-spawn failure in `execute_prepared_review` share `_pool`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Uses deterministic ordered tuple captured at `prepare_review_job`. |
| 6. Authority, identity and scope | `holds` | `_readable_binding_refs` filters `fallback_pool` by exact 5-tuple binding and live ACL/policy before emitting `material_refs`. |
| 7. Fail closed at limits and on the unknown | `holds` | When `manual_submission_enabled=False`, `material_refs` remains `None` regardless of `fallback_pool`. |
| 8. What actually left, and to whom | `holds` | `fallback_pool` is stored solely on `PreparedReviewJob` (never serialized into `outbound_payload`). |
| 9. The world outside the daemon | `not applicable` | Pure domain job state. |
| 10. Evidence and oracles | `fixed here` | Verified default-arg `execute_prepared_review` retains `local_readable.source_ref` in `fallback.material_refs`. |
| 11. The document agrees with itself | `holds` | Documented in §2 and §4. |

### Minor M3 (`Lens 8` — `summary_kind` internal-token & forbidden-key scan)
1. **Invariant:** Every string field serialized into outbound review items (`summary_kind` as well as `content`) must be free of forbidden internal key markers and internal provenance/binding identifiers.
2. **Sibling sweep:** Checked `OutboundReviewItem` (`content_kind`, `summary_kind`, `content` — `content_kind` comes from validated `ReviewSourceKind` enum), updated `_content_carries_internal_ref` to reject `item.summary_kind.strip().lower() in FORBIDDEN_OUTBOUND_CONTENT_KEYS` and include `item.summary_kind` in stack scanning, extended `extra_tokens` in `_evaluate_candidate` with `(live.session_ref, live.task_id, live.job_id, live.checkout_id)`, checked `build_skill_review_fallback`, and added test cases + `drop_summary_kind_scan` mutant kill.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless sanitization scan on candidate projection. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-evaluated at both `prepare_review_job` and `recheck_before_send`. |
| 3. Old binaries, old data, version fences | `holds` | Schema projection fields unchanged. |
| 4. Every path to the same invariant | `fixed here` | All `OutboundReviewItem` fields covered: `content_kind` (enum-restricted), `summary_kind` (scanned), `content` (scanned). |
| 5. Concurrency, shutdown and cutoffs | `holds` | Case/whitespace normalized (`strip().lower()`), bounded iterative traversal. |
| 6. Authority, identity and scope | `holds` | Scans `job_id`, `checkout_id`, `task_id`, `session_ref`, `source_ref`, `lineage`, `segment_id`, `completed_model_call_id`, `internal_receipt_ids`. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes with `DERIVED_FIELD_CARRYING_REF` on any forbidden key/token match. |
| 8. What actually left, and to whom | `fixed here` | `summary_kind` cannot smuggle `source_ref` or internal IDs past `content` filtering. |
| 9. The world outside the daemon | `not applicable` | Pure domain scan + fake runner. |
| 10. Evidence and oracles | `fixed here` | Verified RED before fix (`0` excluded -> `2` excluded after), GREEN, and killed `drop_summary_kind_scan`. |
| 11. The document agrees with itself | `holds` | Documented in §2 and §5. |

### Minor M4 (`Lens 11` — Retry `provider_egress` test/comment alignment)
1. **Invariant:** Test descriptions and assertions must accurately distinguish independent retry failure causes (`approval` revoked vs. lineage `provider_egress_enabled=False`) and prove each blocks retry on its own.
2. **Sibling sweep:** Checked `_check_new_recipient_lineage`, `recheck_before_send`, and `test_runner_drift_before_send_does_not_spawn` step #8; split into accurate comment for approval revocation plus a separate retry test toggling `provider_egress_enabled=False` on `REPO_ID` with an active unrevoked approval (`invoked=False`, `source_unavailable`, `invocation_count == 1`).
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory retry gate test. |
| 2. Restore, rollback and migration rewind state | `holds` | Live `provider_egress_enabled` flag re-read before retry attempt 2. |
| 3. Old binaries, old data, version fences | `holds` | No stale cached egress flag trusted across attempts. |
| 4. Every path to the same invariant | `fixed here` | Both initial prepare and retry (`recheck_before_send`) independently check live `provider_egress_enabled`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Retry gate runs synchronously before `runner.run`. |
| 6. Authority, identity and scope | `holds` | Tests both revoked approval and disabled repo `provider_egress_enabled` separately. |
| 7. Fail closed at limits and on the unknown | `holds` | Disabling `provider_egress` fails closed to `source_unavailable` with 0 retry spawns. |
| 8. What actually left, and to whom | `holds` | 0 bytes leave on retry attempt 2 under either condition. |
| 9. The world outside the daemon | `not applicable` | Fake runner retry simulation. |
| 10. Evidence and oracles | `fixed here` | Both retry cases pass and contribute to killing `drop_lineage_egress_check` and `drop_pre_send_source_recheck`. |
| 11. The document agrees with itself | `fixed here` | Comment and test body match 1:1; documented in §4. |

### Minor M5 (`Lens 7` — `unknown_lineage` / missing lineage closed on `RESEND` too)
1. **Invariant:** Items with unknown or missing source lineage (`unknown_lineage=True` or empty `lineage`) must never leave the daemon on either the `RESEND` or `APPROVED_NEW_RECIPIENT` branch (§8.10:877, §14.2:1392).
2. **Sibling sweep:** Moved `if item.unknown_lineage or not item.lineage: return None, ExclusionReason.FORBIDDEN_LINEAGE_SOURCE` ahead of the `RESEND` vs `APPROVED_NEW_RECIPIENT` split in `_evaluate_candidate`, keeping known-lineage `RESEND` independent of `provider_egress_enabled` (Dataset 1 with `provider_egress_enabled=False` still sends) while rejecting `unknown_lineage=True` or `lineage=frozenset()` on both branches; checked `_check_new_recipient_lineage` (removed duplicate guard) and `build_skill_review_fallback` (local `material_refs` only). Added `RESEND` negative twins + positive twin and killed `drop_resend_unknown_lineage`.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain candidate filter. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-evaluated at `recheck_before_send` as well as `prepare_review_job`. |
| 3. Old binaries, old data, version fences | `holds` | Rejects legacy/synthetic candidates missing `LineageRef` provenance. |
| 4. Every path to the same invariant | `fixed here` | Single shared guard in `_evaluate_candidate` governs both `RESEND` and `APPROVED_NEW_RECIPIENT`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Negative cases use `sequence=8,9 <= 10` so they are not shadowed by model-call cutoffs. |
| 6. Authority, identity and scope | `holds` | Known `lineage` on `RESEND` still respects same-recipient disclosure without requiring `provider_egress_enabled=True`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | `unknown_lineage=True` and empty `lineage` fail closed on both branches (`FORBIDDEN_LINEAGE_SOURCE`). |
| 8. What actually left, and to whom | `holds` | Items of unknown provenance never leave under either branch. |
| 9. The world outside the daemon | `not applicable` | Pure domain filter. |
| 10. Evidence and oracles | `fixed here` | Observed RED before fix (`[] != [...]`), GREEN after fix, and killed `drop_resend_unknown_lineage`. |
| 11. The document agrees with itself | `fixed here` | Aligns with §8.10:877 and §14.2:1392; documented in §5 & §6. |


---

## 8. Stage-2 Codex Finding Remediation Notes (3-Part Fix Notes for `#25`)

### Stage-2 F1 (`Important` — Lens 8: Pre-Send Byte Integrity)
1. **Invariant:** Pre-send validation must confirm that the serialized outbound payload, its item closure, schema/prompt versions, and canonical bytes match the exact freshly computed projection of the revalidated selected items.
2. **Sibling sweep:** Extracted shared `_build_outbound_payload(selected)` used by both `prepare_review_job` and `recheck_before_send`; updated `recheck_before_send` to verify `job.outbound_payload == expected` AND `payload_items_bytes == expected.canonical_bytes` (catching `int`/`bool` equality quirks) AND `len(expected.canonical_bytes) <= MAX_REVIEW_OUTBOUND_BYTES` AND `win == meta.window_digest`; checked `execute_prepared_review` (consumes `gate.outbound_bytes` directly from `recheck_before_send`) and `build_skill_review_fallback` (does not send outbound bytes). Added Stage-2 tests for tampered `canonical_bytes` with recomputed digest, tampered `items`, tampered `schema_version`/item count, and retry-path tampering; killed `drop_pre_send_payload_projection_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory payload verification; fails closed with `BrainError(INVALID_INPUT)` before send. |
| 2. Restore, rollback and migration rewind state | `holds` | Restored or tampered `PreparedReviewJob` payloads cannot bypass canonical projection check on send/retry. |
| 3. Old binaries, old data, version fences | `holds` | `schema_version` and `prompt_version` tampering on `outbound_payload` raises `INVALID_INPUT`. |
| 4. Every path to the same invariant | `fixed here` | `prepare_review_job` and `recheck_before_send` share `_build_outbound_payload`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Byte-size limit `<= MAX_REVIEW_OUTBOUND_BYTES` checked on canonical projection before runner spawn. |
| 6. Authority, identity and scope | `holds` | Selected items stay pinned to `meta.window_digest` and `expected.canonical_bytes`. |
| 7. Fail closed at limits and on the unknown | `holds` | Any projection, version, digest, or bool/int item discrepancy raises `INVALID_INPUT` with 0 invocations. |
| 8. What actually left, and to whom | `fixed here` | Tampered bytes with recomputed `payload_digest` can never reach `runner.run`. |
| 9. The world outside the daemon | `not applicable` | Fixture `FakeSendPointRunner` only. |
| 10. Evidence and oracles | `fixed here` | Verified Stage-2 RED -> GREEN across initial & retry tampering + killed `drop_pre_send_payload_projection_check`. |
| 11. The document agrees with itself | `fixed here` | Documented in §2, §4, and §5. |

### Stage-2 F2 (`Important` — Lens 6: Source Repo Presence in Lineage & Policy Recheck)
1. **Invariant:** Outbound selection requires the item's own `(owner_id, repo_id)` to be represented in `item.lineage` alongside valid owner-matching `RepoPolicy` records for every lineage entry, and new-recipient egress additionally requires live `provider_egress_enabled` on both `item.repo_id` and every inherited lineage repo while same-recipient `RESEND` preserves `provider_egress_enabled=False`.
2. **Sibling sweep:** Added `_lineage_policies_valid(item, live, *, require_egress: bool)` shared by `_evaluate_candidate` (`require_egress=False`, governing both `RESEND` and `APPROVED_NEW_RECIPIENT`) and `_check_new_recipient_lineage` (`require_egress=True`); checked `recheck_before_send` (calls `_evaluate_candidate` for both branches on send/retry), `_source_access_error` (already checks per-lineage quarantine/tombstone/expiry/read ACL), and `_readable_binding_refs` (local agent fallback refs only, intentionally independent of egress). Added `F2a` (`REPO_EGRESS_OFF_ID` item omitting own repo) and `F2b` (`RESEND` missing own-repo, missing `RepoPolicy`, cross-owner `RepoPolicy`, retry disappearance, and positive `RESEND` with `provider_egress_enabled=False`); killed `drop_own_repo_in_lineage_check` and `drop_resend_lineage_policy_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure candidate & policy gate. |
| 2. Restore, rollback and migration rewind state | `holds` | Disappearing/rewound lineage `RepoPolicy` blocks `RESEND` retry cleanly (`source_unavailable`). |
| 3. Old binaries, old data, version fences | `holds` | Candidates omitting own-repo lineage or referencing missing `RepoPolicy` fail closed. |
| 4. Every path to the same invariant | `fixed here` | `_lineage_policies_valid` shared across initial prep and retry for both `RESEND` and `APPROVED_NEW_RECIPIENT`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Live `policy_view.get_repo_policy` consulted synchronously prior to spawn. |
| 6. Authority, identity and scope | `fixed here` | Enforces own-repo presence in lineage and per-lineage `RepoPolicy.owner_id` on both branches; egress on `APPROVED_NEW_RECIPIENT` only. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing `RepoPolicy` (`None`) returns `FORBIDDEN_LINEAGE_SOURCE` / `source_unavailable`. |
| 8. What actually left, and to whom | `holds` | `provider_egress_enabled=False` content never leaks to new recipients; valid `RESEND` disclosure stays intact. |
| 9. The world outside the daemon | `not applicable` | Fixture policy store and runner only. |
| 10. Evidence and oracles | `fixed here` | Added `F2a`/`F2b` positive+negative cases and killed `drop_own_repo_in_lineage_check` and `drop_resend_lineage_policy_check`. |
| 11. The document agrees with itself | `fixed here` | Updated §4, §5, and §6. |

### Stage-2 F3 (`Important` — Lens 8: Internal & Sibling Token Coverage)
1. **Invariant:** Outbound projection must reject any item whose `summary_kind` or nested `content` contains any live execution/host-receipt context identifier or any provenance/receipt token belonging to any sibling item in the review pool.
2. **Sibling sweep:** Added `_item_internal_tokens` and `_live_internal_tokens(live, pool)` scanning `owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`, `job_id`, `principal.principal_id`, `principal.machine_id`, `registered_observer_channels`, `host_receipt.{receipt_id, observer_channel_id, receipt_digest}`, plus every pool candidate's `source_ref.{id, digest}`, `lineage` `source.{id, digest}`, `internal_receipt_ids`, `source_segment.segment_id`, `model_exchange.segment_id`, and `model_exchange.completed_model_call_id`; wired into `_evaluate_candidate`, `prepare_review_job` (with full `ordered`), and `recheck_before_send` (with `_pool(job, fallback_candidates)`). Checked `_readable_binding_refs` (local agent `ObjectRef`s only, never serialized outbound). Added 10 smuggled-token tests + `recheck_before_send` sibling-pool test; killed `drop_live_and_sibling_tokens`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless candidate token inspection. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-evaluated in `recheck_before_send` against current `live` + `fallback_pool`. |
| 3. Old binaries, old data, version fences | `holds` | Outbound JSON projection schema untouched. |
| 4. Every path to the same invariant | `fixed here` | `_live_internal_tokens` shared by `_evaluate_candidate`, `prepare_review_job`, and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Smuggling test uses `last_verified_model_call_seq=50` so F3 runs unshadowed by cutoff checks. |
| 6. Authority, identity and scope | `fixed here` | Protects principal, machine, owner, repo, receipt, observer channel, and sibling provenance IDs. |
| 7. Fail closed at limits and on the unknown | `holds` | Any matched token or forbidden key excludes with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable`. |
| 8. What actually left, and to whom | `fixed here` | Verified 0 live or sibling tokens appear in outbound bytes across `summary_kind` and nested `content`. |
| 9. The world outside the daemon | `not applicable` | Pure projection + fake runner. |
| 10. Evidence and oracles | `fixed here` | Observed Stage-2 RED (`[] != [...]`) -> GREEN and killed `drop_live_and_sibling_tokens`. |
| 11. The document agrees with itself | `holds` | Documented in §2 and §5. |

### Stage-2 F4 (`Important` — Lens 7: Fail Closed on Unconfigured `quota_remaining=None`)
1. **Invariant:** Headless review execution requires a confirmed positive integer quota balance; unconfigured or boolean/non-positive quota values must fail closed as `quota_exhausted` with zero runner spawns.
2. **Sibling sweep:** Checked `_check_live_execution_gates` (`quota_bad = live.quota_remaining is None or isinstance(live.quota_remaining, bool) or live.quota_remaining <= 0`), `ReviewLiveContext` (default `quota_remaining: int | None = None`), `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` (both call `_check_live_execution_gates`). Checked `sp4_review_input_fixtures.make_live_context` (explicitly sets `quota_remaining=20` for positive baselines). Added `quota_remaining=None` prepare + retry tests; killed `allow_none_quota_remaining`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Read-only gate; no quota decrement in fixture layer. |
| 2. Restore, rollback and migration rewind state | `holds` | Missing quota after restore/reset immediately blocks send/retry (`quota_exhausted`). |
| 3. Old binaries, old data, version fences | `holds` | Legacy contexts omitting `quota_remaining` (`None`) fail closed instead of allowing unlimited runs. |
| 4. Every path to the same invariant | `holds` | Prepare and retry both pass through `_check_live_execution_gates`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Rejects `None`, `bool`, and `<= 0` before O9 receipt check or runner invocation. |
| 6. Authority, identity and scope | `holds` | Preserves valid `manual_submission_enabled` fallback behavior alongside `quota_exhausted`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | `quota_remaining=None` fails closed with `quota_exhausted` (SP4-0 §3 #4). |
| 8. What actually left, and to whom | `holds` | 0 outbound bytes and 0 runner spawns when quota is unconfigured. |
| 9. The world outside the daemon | `not applicable` | Fixture context & fake runner. |
| 10. Evidence and oracles | `fixed here` | Tested `quota_remaining=None` at prepare & retry + killed `allow_none_quota_remaining`. |
| 11. The document agrees with itself | `fixed here` | Updated §4, §5, and §6. |

### Stage-2 F5 (`Important` — Lens 4 & 6: Direct Fallback Builder Policy Check)
1. **Invariant:** Every fallback construction path must suppress `material_refs` and `requires_agent_submission` whenever the live policy store lacks a matching-owner `RepoPolicy` with `manual_submission_enabled=True`, regardless of caller boolean inputs.
2. **Sibling sweep:** Extracted `_manual_allowed_for(owner_id, repo_id, policy_view)` and `_build_fallback_from_refs` shared across `build_skill_review_fallback`, `_check_live_execution_gates`, `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` (which also delegates post-spawn failure through `_fb` -> `build_skill_review_fallback` rather than trusting stale booleans). Added direct fallback tests with `manual_submission_enabled=True` under store `manual_submission_enabled=False`, `owner_id` mismatch, and missing `RepoPolicy` plus positive twin; killed `trust_caller_manual_flag_in_fallback`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless fallback builder. |
| 2. Restore, rollback and migration rewind state | `holds` | Live `policy_view.get_repo_policy` governs direct fallback calls after policy changes. |
| 3. Old binaries, old data, version fences | `holds` | Callers passing legacy `manual_submission_enabled=True` cannot bypass live policy. |
| 4. Every path to the same invariant | `fixed here` | Shared `_manual_allowed_for` enforces policy across direct and job-gated paths. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checked synchronously before reading `_readable_binding_refs`. |
| 6. Authority, identity and scope | `fixed here` | Requires `policy is not None and policy.owner_id == owner_id and policy.manual_submission_enabled`. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing repo policy fails closed to `blocked_by_policy` (`material_refs=None`). |
| 8. What actually left, and to whom | `holds` | Disabled manual submission strips `"material_refs"` from serialized fallback dict. |
| 9. The world outside the daemon | `not applicable` | Pure fallback DTO + fake store. |
| 10. Evidence and oracles | `fixed here` | Added 3 negative direct-fallback cases + positive twin; killed `trust_caller_manual_flag_in_fallback`. |
| 11. The document agrees with itself | `fixed here` | Updated §4 and §5. |

### Stage-2 F6 (`Important` — Lens 10: Unshadowed Retry Regression Tests)
1. **Invariant:** Retry regression tests must preserve all unrelated candidate, digest, and repo-policy preconditions so failure is proven by the targeted retry guard alone rather than an earlier check.
2. **Sibling sweep:** Checked all retry assertions in `test_sp4_review_input.py`: fixed `test_model_exchange_binding_checked_at_prepare_and_retry` to keep `bad_mx.item_digest == single_cand.content_digest` (and assert `blocked_reason == "source_unavailable"`) so `DIGEST_MISMATCH` never shadows `mx.segment_id`/`mx.recipient_profile`; fixed `test_discard_authority_and_lineage_acl_guards_unshadowed` step #5 retry to mutate a *secondary* lineage repo's `owner_id` (not `REPO_ID`, asserting `fallback.reason == "source_unavailable"` and `material_refs`) so `_manual_allowed` never shadows `_lineage_policies_valid`; verified retry steps in `test_runner_drift_before_send_does_not_spawn` (approval revoked / `provider_egress` off). Proved 3 retry-only kills (`retry_only_drop_mx_segment_binding`, `retry_only_drop_mx_recipient_binding`, `retry_only_drop_lineage_owner_match`) when `prepare_review_job` ran cleanly prior to mutation.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Retry test suite on prepared jobs. |
| 2. Restore, rollback and migration rewind state | `holds` | Mutates prepared job / secondary repo policy between prepare and retry. |
| 3. Old binaries, old data, version fences | `holds` | `item_digest` remains valid on retry proof probes. |
| 4. Every path to the same invariant | `holds` | Both prepare and retry paths independently exercise the exact same guard. |
| 5. Concurrency, shutdown and cutoffs | `holds` | All retry items stay within `sequence <= 10` cutoff. |
| 6. Authority, identity and scope | `fixed here` | Secondary lineage repo owner mismatch triggers `source_unavailable` rather than `blocked_by_policy`. |
| 7. Fail closed at limits and on the unknown | `holds` | Incomplete proof and mismatched `segment_id`/`recipient_profile` yield `source_unavailable` + 0 spawns. |
| 8. What actually left, and to whom | `holds` | 0 outbound spawns across all retry failure probes. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Unshadowed both retry tests and verified 3 explicit retry-only mutant kills. |
| 11. The document agrees with itself | `fixed here` | Documented exact retry assertions in §4 and §5. |

### Stage-2 M1 (`Minor` — Lens 5 & 11: Single-Pass `prelim` Digest/Refs in `prepare_review_job`)
1. **Invariant:** Within a single `prepare_review_job` pre-job/zero-eligible failure, `source_window_digest` and `fallback.material_refs` must be derived from a single evaluation of `_readable_binding_refs` so live policy drift between reads cannot split them.
2. **Sibling sweep:** Refactored `prepare_review_job` to evaluate `_readable_binding_refs` once inside `fail_with_prelim` and construct `SkillReviewFallback` via `_build_fallback_from_refs` without re-invoking `build_skill_review_fallback` / `_readable_binding_refs`; checked `recheck_before_send` and `execute_prepared_review` (already bind `meta.window_digest` once prior to single `_fb` call). Added `FlappingAclPolicyView` test; killed `double_read_prelim_in_prepare`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory failure outcome assembly. |
| 2. Restore, rollback and migration rewind state | `holds` | Single read prevents mid-call ACL flip from desynchronizing digest vs refs. |
| 3. Old binaries, old data, version fences | `holds` | `window_digest` schema v1 preserved. |
| 4. Every path to the same invariant | `fixed here` | Both pre-job gate failure and zero-eligible-selection paths use `fail_with_prelim`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | `_readable_binding_refs` runs strictly once per `fail_with_prelim`. |
| 6. Authority, identity and scope | `holds` | `manual` already resolved by `_check_live_execution_gates`. |
| 7. Fail closed at limits and on the unknown | `holds` | Discarded gates still emit `fallback=None` with exact `p_digest`. |
| 8. What actually left, and to whom | `holds` | `material_refs` matches `source_window_digest` 1:1. |
| 9. The world outside the daemon | `not applicable` | Pure computation + proxy view. |
| 10. Evidence and oracles | `fixed here` | Verified with `FlappingAclPolicyView` + killed `double_read_prelim_in_prepare`. |
| 11. The document agrees with itself | `fixed here` | Updated §2 and §5. |

### Stage-2 M2 (`Minor` — Lens 10: Independent Literal Versions in `expected_outbound_bytes`)
1. **Invariant:** Test expectation helpers must compute expected outbound JSON bytes from requirement specification literals rather than importing production schema/prompt constants under test.
2. **Sibling sweep:** Checked `tests/support/sp4_review_input_fixtures.py` and `tests/integration/test_sp4_review_input.py`: replaced `REVIEW_INPUT_SCHEMA_VERSION`, `REVIEW_PROMPT_VERSION`, and `MAX_REVIEW_OUTBOUND_BYTES` usage in `sp4_review_input_fixtures.py` with `"skill_review_input_v1"`, `"skill_review_prompt_v1"`, and `32 * 1024`; checked `test_sp4_review_input.py` (`MAX_REVIEW_OUTBOUND_BYTES` there generates oversized payload `+ 1024` and can stay / requirement `<= 32 KiB`).
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Test helper only. |
| 2. Restore, rollback and migration rewind state | `not applicable` | Test helper only. |
| 3. Old binaries, old data, version fences | `fixed here` | Catches accidental version drift in `review_input.py` against literal spec strings. |
| 4. Every path to the same invariant | `holds` | All fixture datasets share literal `expected_outbound_bytes`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checks literal `32 * 1024` byte bound. |
| 6. Authority, identity and scope | `not applicable` | Test oracle only. |
| 7. Fail closed at limits and on the unknown | `holds` | Pins exact schema/prompt strings from §8.10. |
| 8. What actually left, and to whom | `holds` | Pins exact byte oracle independent of production constants. |
| 9. The world outside the daemon | `not applicable` | Test oracle only. |
| 10. Evidence and oracles | `fixed here` | Removed production constant imports from `expected_outbound_bytes`. |
| 11. The document agrees with itself | `fixed here` | Documented in §1. |

### Stage-2 M3 (`Minor` — Lens 6: `verify_review_profile_receipt` Trust Boundary Note)
1. **Invariant:** Pure verification of unkeyed `ReviewHostReceipt` objects relies on caller enforcement of the root-owned trusted policy store source and a finite positive age limit.
2. **Sibling sweep:** Checked `verify_review_profile_receipt` docstring/code, `ReviewLiveContext` (`max_receipt_age_s`), `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` header/§6, and existing callers (fixture context supplies `max_receipt_age_s=3600.0`).
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Contract/trust-boundary documentation. |
| 2. Restore, rollback and migration rewind state | `holds` | Stale receipts beyond finite `max_age_s` fail closed (`receipt_expired`). |
| 3. Old binaries, old data, version fences | `holds` | `schema_version` and `receipt_digest` verified alongside trusted-store precondition. |
| 4. Every path to the same invariant | `holds` | `_check_live_execution_gates` routes all receipt checks through `verify_review_profile_receipt`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Requires finite positive `max_receipt_age_s` in SP4-1/SP4-3 callers. |
| 6. Authority, identity and scope | `fixed here` | Explicitly documents root-owned trusted policy store precondition. |
| 7. Fail closed at limits and on the unknown | `holds` | Rejects `None`, `FIXTURE`, unregistered channel, negative skew `<-60s`, and expired receipts. |
| 8. What actually left, and to whom | `holds` | Unverified profiles yield 0 spawns (`profile_unverified`). |
| 9. The world outside the daemon | `holds` | Receipt origin belongs to root-owned policy store outside unprivileged caller control. |
| 10. Evidence and oracles | `holds` | Fixture negative tests cover missing, `FIXTURE`, unregistered channel, expired, and drifted receipts. |
| 11. The document agrees with itself | `fixed here` | Documented identically in `verify_review_profile_receipt` docstring and note header. |
