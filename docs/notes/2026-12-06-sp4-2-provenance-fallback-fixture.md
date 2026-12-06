# SP4-2 Provenance, Outbound Projection & Fallback Fixture Suite

**Date:** 2026-12-06  
**Baseline:** `33f017fa52f22673f348721e69ae182412123326` (`33f017f`)  
**Scope:** Explicitly scoped as **`fixture`** (`FIXTURE_SCOPE_LABEL = "fixture"`) until SP3 skill store/usage/pin APIs and SP4-1/SP4-3 daemon orchestration integrate.  
**Specification sources:**
- `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md` (§7.2, §7.4, §8.10, §14.2, §20 cases 88–89, 98)
- `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md` (§3 proposals #1–#4, §4 O9 profiles)
- Coordinator Stream B SP4-2 plan anchors (`#2`; note `docs/superpowers/plans/2026-12-05-sp4-review-promotion.md` is not present on baseline `33f017f`)

---

## 1. Owned Deliverables

1. `src/superbrain/domain/improvement/__init__.py` — package re-exports (65 lines).
2. `src/superbrain/domain/improvement/review_input.py` — pure `domain`-layer provenance selection, canonical outbound projection, O9 host receipt verification, live pre-send/retry gate, and fallback builder (598 lines; imports only stdlib, `superbrain.core`, and `superbrain.ports`).
3. `tests/support/sp4_review_input_fixtures.py` — synthetic datasets, mutable `FakePolicyStore` (with `unfiltered_approval_override` and `lineage_override` support), and `FakeSendPointRunner` capturing exact UTF-8 bytes at the send point (823 lines).
4. `tests/integration/test_sp4_review_input.py` — 8 integration fixture tests covering Datasets 1–3, exclusion matrix + positive twins, drift/retry rechecks, `ModelExchangeProof` segment/profile binding (`F1`), unshadowed discard/authority/lineage-ACL guards (`F2`), and `M1`–`M5` invariants (1025 lines).
5. `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` — this handoff note + 3-part fix notes (`#14`).

---

## 2. Outbound Canonical Projection, Window Digest Contract & Internal-Only Metadata

Outbound bytes use `superbrain.core.canonical.canonical_json` (`REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"`, `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, bounded by `MAX_REVIEW_OUTBOUND_BYTES = 32768`). Each item projects **only** `{"content_kind", "summary_kind", "content"}`.

**Fallback `source_window_digest` definition (`M1`):**
- **Pre-job block / zero eligible items** (`gate_reason is not None` before selection, or `not selected` in `prepare_review_job`): `window_digest` pins `_readable_binding_refs` (the exact readable binding `material_refs` tuple — binding + `session_ref` + allowed kind + valid digest + passing `_source_access_error`, excluding tampered/cross-session/brain-patch/denied items). When all readable items in a binding are eligible (e.g., Dataset 1), pre-job fail and post-selection fail emit the exact same `source_window_digest`.
- **Post-selection** (`input_too_large`, `PreparedReviewJob`, and all `recheck_before_send` / retry failures): `window_digest` pins the job's selected eligible `source_refs` (`meta.window_digest`), while `fallback_pool` on `PreparedReviewJob` (`M2`) preserves all ordered candidates so `recheck_before_send` / `execute_prepared_review` dynamically re-check readable unselected binding items even when `fallback_candidates` is omitted.

**Internal-only metadata pinned in `ReviewJobInternalMetadata` / `SkillReviewFallback` and forbidden from outbound `summary_kind` & `content`:**
- Identifiers & bindings: `job_id`, `owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`, `raw_session_id`
- Provenance pointers & receipts: `source_refs` (`ObjectRef`), `lineage` (`LineageRef` set), `internal_receipt_ids` (`served-rcpt-*`, `read-ack-*`, `rcpt-*`), `segment_id` (`seg-*`), `completed_model_call_id` (`mcall-*`), `observer_channel_id`, `window_digest`
- Key/token sanitization (`M3`): `_content_carries_internal_ref` scans `item.summary_kind` against `FORBIDDEN_OUTBOUND_CONTENT_KEYS` and token matches (`source_ref.id/digest`, `session_ref`, `task_id`, `job_id`, `checkout_id`, `internal_receipt_ids`, `lineage` IDs/digests, `segment_id`, `completed_model_call_id`), plus all nested dict keys/strings inside `item.content` (`DERIVED_FIELD_CARRYING_REF`).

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
| `manual_submission_enabled = False` | `False` | `False` | `blocked_by_policy` | `material_refs is None`; `"material_refs" not in fallback.to_dict()`; `requires_agent_submission is False` |
| `agent_submitted_skill`, `review_success_marker_set`, `history_unknown_marker_set`, `has_review_material=False`, `session_record` binding/principal mismatch | `False` | `True` | `agent_already_submitted_skill` / `review_success_marker_set` / `skill_review_history_unknown` / `no_review_material` / `binding_mismatch` | `fallback is None` |
| Retry after attempt 1 (`exit_code=1`): approval revoked, approval store returns wrong owner/repo, `provider_egress_enabled=False`, cross-owner lineage repo, or `ModelExchangeProof` segment/recipient mismatch | `1` then `False` | `False` | `source_unavailable` | Retry spawn blocked (`invocation_count == 1`) |
| `session_record.state == SessionState.ACTIVE` / `quota_remaining == 0` / `accounting_locked = True` / payload `> 32 KiB` | `False` | `True` (active) / `False` | `session_still_active` / `quota_exhausted` / `accounting_locked` / `input_too_large` | Exact reason & 0 invocations |

---

## 5. Verification & Mutation Receipts (After Final Edit)

1. **Strict TDD RED (initial baseline before creating `src/superbrain/domain/improvement/`):**
   - `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `EXIT_CODE=2` (`ModuleNotFoundError: No module named 'superbrain.domain.improvement'`, `1 error in 1.44s`).
   - Round-2 RED for `M3`/`M5` before `review_input.py` patch: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 7 passed in 0.29s` (`test_summary_kind_resend_lineage_default_pool_and_digest_consistency` failed on `summary_kind` and `RESEND` `unknown_lineage`/empty `lineage`).
2. **Static & Architecture Gates (after final code & test edit):**
   - `review_input.py` line count: `598` lines (`<= 600` architecture limit passes).
   - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!`
   - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 571 source files`
   - `.venv\Scripts\lint-imports.exe` -> `Analyzed 278 files, 1882 dependencies. Contracts: 2 kept, 0 broken.`
3. **Python 3.14.3 GREEN (`.venv`, `superbrain.__file__` in workspace `src\superbrain\__init__.py`):**
   - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_input.py` -> `17 passed in 6.92s`.
4. **Python 3.11.9 GREEN (`venv311` with `PYTHONPATH=<ws>\src;<ws>`):**
   - `superbrain.__file__` resolved to `<ws>\src\superbrain\__init__.py` -> `17 passed in 6.80s`.
5. **Isolated Temp-Copy Behavioral Mutation Kills (`15/15 KILLED`):**
   - `drop_session_filter`: killed (`1 failed, 7 passed in 0.77s`, `:269`).
   - `drop_account_identity_check`: killed (`2 failed, 6 passed in 0.66s`, `:125`, `:269`).
   - `drop_lineage_egress_check`: killed (`3 failed, 5 passed in 0.59s`, `:173`, `:323`, plus new retry check).
   - `leak_material_refs_under_manual_disabled`: killed (`2 failed, 6 passed in 0.66s`, `:512`, `:659`).
   - `drop_pre_send_source_recheck`: killed (`3 failed, 5 passed in 0.43s`, `:454` + new retry guards).
   - `drop_mx_segment_binding`: killed (`1 failed, 7 passed in 0.45s`, `test_model_exchange_binding_checked_at_prepare_and_retry:755`).
   - `drop_mx_recipient_binding`: killed (`1 failed, 7 passed in 0.47s`, `test_model_exchange_binding_checked_at_prepare_and_retry:755`).
   - `drop_has_review_material`: killed (`1 failed, 7 passed in 0.58s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:794`).
   - `drop_history_unknown`: killed (`1 failed, 7 passed in 0.39s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:803`).
   - `drop_session_record_binding`: killed (`1 failed, 7 passed in 0.40s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:819`).
   - `drop_approval_owner_repo`: killed (`1 failed, 7 passed in 0.47s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:835`).
   - `drop_lineage_owner_match`: killed (`1 failed, 7 passed in 0.42s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:865`).
   - `drop_lineage_acl`: killed (`1 failed, 7 passed in 0.56s`, `test_discard_authority_and_lineage_acl_guards_unshadowed:894`).
   - `drop_summary_kind_scan`: killed (`1 failed, 7 passed in 0.47s`, `test_summary_kind_resend_lineage_default_pool_and_digest_consistency:969`).
   - `drop_resend_unknown_lineage`: killed (`2 failed, 6 passed in 0.67s`, `:217` and `:969`).

---

## 6. Overall 11-Lens Check (`skills/review-lens/SKILL.md`)

| Lens | Status | Check / Rationale |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain selection and in-memory fixture fakes without multi-step persistence; idempotency/discard flags (`agent_submitted_skill`, `review_success_marker_set`, `history_unknown_marker_set`, `has_review_material`) and `window_digest` / `outbound_payload` integrity are enforced in `recheck_before_send`. |
| 2. Restore, rollback and migration rewind state | `holds` | Rewound/revoked/expired (`now >= expires_at`) approvals, `history_unknown_marker_set`, drifted `pinned_fingerprint`, and reopened/active `SessionRecord.state` fail closed on prepare and live retry (`profile_unverified`, `source_unavailable`, `skill_review_history_unknown`, `session_still_active`) with 0 runner spawns. |
| 3. Old binaries, old data, version fences | `holds` | `verify_review_profile_receipt` pins `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, `ReviewReceiptKind.NATIVE` (rejecting `FIXTURE`), digest verification, and `window_digest` `schema_version = 1`; payload item counts and digests are re-checked before send. |
| 4. Every path to the same invariant | `fixed here` | `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` share `_check_live_execution_gates`, `_evaluate_candidate`, `_readable_binding_refs`, and `_pool`; `build_skill_review_fallback` shares `_source_access_error` and `_readable_binding_refs`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Enforces `last_verified_model_call_seq` and UTC timestamp cutoffs, UTC `max_age_s` + future-skew bounds (`60s`), exact `expires_at <= now` expiry boundary, `quota_remaining <= 0`, `accounting_locked`, and re-evaluates before retry. |
| 6. Authority, identity and scope | `fixed here` | Pins full 4-tuple binding, `session_ref`, `SessionRecord` vs live binding/principal, full `RecipientProfile.segment_key()`, repo+owner-checked unrevoked/unexpired `NewRecipientApproval` (tested unshadowed), per-`LineageRef` `owner_id` + `provider_egress_enabled` + `read_acl`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects `incomplete_recipient_profile` (`"unknown"`), malformed/incomplete `ModelExchangeProof`, `unknown_lineage=True` and empty `lineage` on both `RESEND` and `APPROVED_NEW_RECIPIENT`, missing policy, and payloads `> 32 KiB`. |
| 8. What actually left, and to whom | `fixed here` | `ModelExchangeProof` binds `segment_id` + full `segment_key()` before `RESEND`; `_content_carries_internal_ref` scans `summary_kind` and nested `content` for forbidden keys and internal tokens (`source_ref`, `session_ref`, `task_id`, `job_id`, `checkout_id`, `lineage`, `segment_id`, `mcall`, receipts); `FakeSendPointRunner` pins exact bytes. |
| 9. The world outside the daemon | `not applicable` | Explicitly scoped as `fixture` (`FakeSendPointRunner`); no live OS subprocess is spawned here (covered by Stream A O9 hardening). |
| 10. Evidence and oracles | `fixed here` | Independent canonical byte oracle (`expected_outbound_bytes`), unshadowed per-guard test cases (`sequence <= 10`, unshadowed `FakePolicyStore` override, positive twins), and 15/15 isolated behavioral mutants killed. |
| 11. The document agrees with itself | `fixed here` | Unified `source_window_digest` contract (`_readable_binding_refs` pre-job vs `sel_refs` post-selection), aligned retry test comments with separate `provider_egress` retry case, verified exact hashes/counts/598 lines, and noted absence of `2026-12-05-sp4-review-promotion.md`. |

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
