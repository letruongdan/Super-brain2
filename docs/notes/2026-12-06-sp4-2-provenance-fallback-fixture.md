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
2. `src/superbrain/domain/improvement/review_input.py` — pure `domain`-layer provenance selection, canonical outbound projection, O9 host receipt verification, live pre-send/retry gate, and fallback builder (600 lines; imports only stdlib, `superbrain.core`, and `superbrain.ports`).
3. `tests/support/sp4_review_input_fixtures.py` — synthetic datasets, mutable `FakePolicyStore`, and `FakeSendPointRunner` capturing exact UTF-8 bytes at the send point.
4. `tests/integration/test_sp4_review_input.py` — integration fixture tests including `test_resend_requires_exact_recipient_and_exposure`, `test_approved_new_recipient_filters_each_source_lineage`, `test_exclusion_matrix_and_positive_twin_capture_exact_bytes`, `test_runner_drift_before_send_does_not_spawn`, and `test_missing_target_profile_and_zero_eligible_fallback_contract`.
5. `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` — this handoff note.

---

## 2. Outbound Canonical Projection vs. Internal-Only Metadata

Outbound bytes use `superbrain.core.canonical.canonical_json` (`REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"`, `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, bounded by `MAX_REVIEW_OUTBOUND_BYTES = 32768`). Each item projects **only** `{"content_kind", "summary_kind", "content"}`.

**Internal-only metadata pinned in `ReviewJobInternalMetadata` / `SkillReviewFallback` and forbidden from outbound bytes:**
- Identifiers & bindings: `job_id`, `owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`, `raw_session_id`
- Provenance pointers & receipts: `source_refs` (`ObjectRef`), `lineage` (`LineageRef` set), `internal_receipt_ids` (`served-rcpt-*`, `read-ack-*`, `rcpt-*`), `segment_id` (`seg-*`), `completed_model_call_id` (`mcall-*`), `observer_channel_id`, `window_digest`
- Key/token sanitization: `FORBIDDEN_OUTBOUND_CONTENT_KEYS` plus token scans reject any `ReviewCandidateItem` carrying internal identifiers or ref keys in `content` (`DERIVED_FIELD_CARRYING_REF`).

### Dataset Summary (Exact Bytes & Runner Invocation Counts)

| Dataset / Scenario | Runner Invocations | Outbound Bytes / Digest | Exclusions / Result |
|---|---:|---|---|
| **Dataset 1** (`build_dataset_1_resend`): `turn-1` + `obs-2` to exact verified `RecipientProfile` | `1` (positive); `0` (different account unapproved); `0` (`local_only` / forged exposure) | **382 bytes** (`sha256:34f6718dd341b87feb5a1894e70d9a9919acecb3ebaebe8310a7da4b4de6feb5`), `window_digest = sha256:1834aad801d4d3c8e54d323b4603c83bed923961a523957d341f907477f19acf`<br>`{"items":[{"content":{"role":"user","text":"Always run uv run --locked pytest before reporting."},"content_kind":"filtered_turn","summary_kind":"user_correction"},{"content":{"command":"uv run --locked pytest -q","exit_code":0},"content_kind":"observed_handoff_item","summary_kind":"command_exit"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | `[]` on happy path; `RECIPIENT_MISMATCH_UNAPPROVED` on account change (`no_eligible_recipient`); `LOCAL_ONLY_EXPOSURE` + `UNKNOWN_EXPOSURE` on local/forged exposure |
| **Dataset 2** (`build_dataset_2_new_recipient`): OpenRouter primary -> approved Anthropic secondary | `1` (approved exact target); `0` (wrong-repo / wrong-account / expired approvals) | **235 bytes** (`sha256:dc9acd689106cb6c6d8b5c1bcd1ef4edb8b124af90e7c42d51d1ed2a0fb1705a`), `window_digest = sha256:89e2aaa677a14d3972fda8a18109ae5331412ab137b67914c2c68c0f4e0b9f4d`<br>`{"items":[{"content":{"role":"user","text":"Pin revision_epoch in SkillRef lookups."},"content_kind":"filtered_turn","summary_kind":"user_correction"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | `('blocked-egress-item', 'forbidden_lineage_source')`; extra negative twins also reject `incomplete-src` (`incomplete_source_profile`) and `unknown-lineage` (`forbidden_lineage_source`) |
| **Dataset 3** (`build_dataset_3_missing_target_or_zero_eligible`): `unknown` target provider/account + local capture | `0` | N/A (blocked at `prepare_review_job`) | `blocked_reason = "profile_unverified"`, `window_digest = sha256:73d9f374077a2afaf7558a21523b1b8fb7c27c7b238752bf39aef78b45b65b37`, `material_refs = (src-local-material-01,)` (excludes `foreign-task-01`) |
| **Exclusion Matrix (unapproved)** (`build_exclusion_matrix_dataset`) | `1` (positive twin sends alongside 10 exclusions) | **395 bytes** (`sha256:37f37f78a10fe0f7ada5c69d4527660871e41e2498c8646d40d6fa8f1bddb30d`), `window_digest = sha256:22c4c10bf3ed818d0d28e4d0c0725bdb96f18d1e9117aca39212fa56ae5f703c`<br>`{"items":[{"content":{"role":"user","text":"Valid correction turn that must send."},"content_kind":"filtered_turn","summary_kind":"user_correction"},{"content":{"command":"pytest -q tests/integration/test_sp4_review_input.py","exit_code":0},"content_kind":"observed_handoff_item","summary_kind":"command_exit"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | 10 excluded items (see §3); zero `FORBIDDEN_*` markers leaked |
| **Exclusion Matrix (same data + exact `NewRecipientApproval`)** | `2` (cumulative; sends 3 items) | **507 bytes** (`sha256:6c1f446e109d04cae89493e8339d0921d74e724496a926df1f396f9defb3e103`), `window_digest = sha256:0027450e729e80e6df229e599828ebbad7c602a9339ff88d32e9a174e2dc18b9`<br>`{"items":[{"content":{"role":"user","text":"Valid correction turn that must send."},"content_kind":"filtered_turn","summary_kind":"user_correction"},{"content":{"text":"FORBIDDEN_ACCOUNT_SWITCH_BYTES"},"content_kind":"filtered_turn","summary_kind":"assistant"},{"content":{"command":"pytest -q tests/integration/test_sp4_review_input.py","exit_code":0},"content_kind":"observed_handoff_item","summary_kind":"command_exit"}],"prompt_version":"skill_review_prompt_v1","schema_version":"skill_review_input_v1"}` | `excl-account-switch` promoted via `APPROVED_NEW_RECIPIENT`; `excl-egress-off-switch` switches to `forbidden_lineage_source`; 8 other exclusions unchanged |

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

## 4. Pre-Send / Retry Recheck & Fallback Matrix (`test_runner_drift_before_send_does_not_spawn` & Dataset 3)

All mutations between `prepare_review_job` and `execute_prepared_review` / `recheck_before_send` produce **0 runner invocations**:

| Live Mutation / Condition | `invoked` | `discarded` | Fallback Reason | `material_refs` Contract |
|---|---:|---:|---|---|
| Profile config digest drift (`pinned_fingerprint` mismatch) | `False` | `False` | `profile_unverified` | Readable refs `(obs-2, turn-1, turn-extra-readable)` (excludes foreign binding) |
| `ReviewReceiptKind.FIXTURE` receipt passed live | `False` | `False` | `profile_unverified` | Readable refs in exact binding |
| Read ACL revoked on `obs-2` | `False` | `False` | `source_unavailable` | Excludes `obs-2`, keeps `(turn-1, turn-extra-readable)` |
| Digest quarantined on `turn-1` | `False` | `False` | `source_unavailable` | Excludes `turn-1`, keeps `(obs-2, turn-extra-readable)` |
| Holder tombstoned on `("event", src-obs-2)` | `False` | `False` | `source_unavailable` | Excludes `obs-2`, keeps `(turn-1, turn-extra-readable)` |
| `post_session_review_enabled = False` | `False` | `False` | `post_session_review_disabled` | Readable refs `(obs-2, turn-1, turn-extra-readable)` |
| `manual_submission_enabled = False` | `False` | `False` | `blocked_by_policy` | `material_refs is None`; `"material_refs" not in fallback.to_dict()`; `requires_agent_submission is False` |
| `agent_submitted_skill = True` or `review_success_marker_set = True` | `False` | `True` | N/A (`fallback is None`) | No pending fallback emitted |
| Attempt 1 fails (`exit_code=1`), approval revoked before Attempt 2 | `1` then `False` | `False` | `source_unavailable` | Retry spawn blocked (`invocation_count == 1`) |
| `session_record.state == SessionState.ACTIVE` | `False` | `True` | N/A (`blocked_reason="session_still_active"`) | Job blocked pre-send |
| `quota_remaining == 0` / `accounting_locked = True` | `False` | `False` | `quota_exhausted` / `accounting_locked` | Readable refs returned |
| Outbound canonical payload `> 32 KiB` | `False` | `False` | `input_too_large` | Readable refs returned |

---

## 5. Verification & Mutation Receipts

1. **Strict TDD RED (recorded prior to creating `src/superbrain/domain/improvement/`):**
   - `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `EXIT_CODE=2` (`ModuleNotFoundError: No module named 'superbrain.domain.improvement'`, `1 error in 1.44s`).
2. **Static & Architecture Gates (after final code edit):**
   - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!`
   - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 571 source files`
   - `.venv\Scripts\lint-imports.exe` -> `Analyzed 278 files, 1882 dependencies. Contracts: 2 kept, 0 broken.`
   - Line count check: `src/superbrain/domain/improvement/review_input.py` = `600` lines (`<= 600` architecture limit passes).
3. **Python 3.14.3 GREEN (`.venv`, `superbrain.__file__` in workspace `src\superbrain\__init__.py`):**
   - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_input.py` -> `14 passed in 6.64s`.
4. **Python 3.11.9 GREEN (`venv311` with `PYTHONPATH=<ws>\src;<ws>`):**
   - `superbrain.__file__` resolved to `<ws>\src\superbrain\__init__.py` -> `14 passed in 5.71s`.
5. **Isolated Temp-Copy Behavioral Mutation Kills (`5/5 KILLED`):**
   - `drop_session_filter`: killed at `test_sp4_review_input.py:269` (`excl-cross-session` leaked into `RESEND`).
   - `drop_account_identity_check` (matching harness/provider/model without `account_digest`): killed at `:125` (`test_resend_requires_exact_recipient_and_exposure`) and `:269` (`excl-account-switch` / `excl-egress-off-switch` leaked into `RESEND`).
   - `drop_lineage_egress_check`: killed at `:173` (`blocked-egress-item` not excluded) and `:323` (`excl-egress-off-switch` selected under `APPROVED_NEW_RECIPIENT`).
   - `leak_material_refs_under_manual_disabled`: killed at `:512` (`material_refs` non-`None`) and `:659` (`'material_refs' not in fallback.to_dict()`).
   - `drop_pre_send_source_recheck`: killed at `:454` (`out_acl.invoked` became `True` after ACL revocation).

---

## 6. 11-Lens Self-Check (`skills/review-lens/SKILL.md`)

| Lens | Status | Check / Rationale |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure domain computation and in-memory fixture fakes without multi-step persistence; idempotency markers (`agent_submitted_skill`, `review_success_marker_set`, `history_unknown_marker_set`) and `window_digest` binding are verified in `recheck_before_send`. |
| 2. Restore, rollback and migration rewind state | `holds` | Rewound/revoked/expired approvals, updated `pinned_fingerprint`, and reopened/active `SessionRecord.state` fail closed on live recheck (`profile_unverified`, `source_unavailable`, `session_still_active`) with 0 runner spawns. |
| 3. Old binaries, old data, version fences | `holds` | `verify_review_profile_receipt` pins `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, native `ReviewReceiptKind.NATIVE` (rejecting `FIXTURE`), digest check, and `window_digest` `schema_version = 1`; unknown/legacy payload digests or schema versions fail closed. |
| 4. Every path to the same invariant | `holds` | Both `prepare_review_job` and `recheck_before_send` invoke `_check_live_execution_gates` and `_evaluate_candidate`, and `build_skill_review_fallback` enforces identical binding (`owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`), `source_kind`, digest integrity, quarantine, tombstone, expiry, and read-ACL checks. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Enforces `last_verified_model_call_seq` and UTC timestamp cutoffs (`AFTER_LAST_VERIFIED_MODEL_CALL`), UTC `max_age_s` + future-skew bounds (`60s`), `quota_remaining <= 0`, `accounting_locked`, and re-evaluates before retry. Multi-process lock contention is deferred to SP4-1/SP4-3 daemon integration. |
| 6. Authority, identity and scope | `holds` | Pins full 4-tuple binding (`owner_id`, `repo_id`, `checkout_id`, `task_id`), `session_ref`, `principal_id`, full 4-tuple `RecipientProfile.segment_key()` (including `account_digest`), repo-scoped unrevoked/unexpired `NewRecipientApproval`, and per-`LineageRef` `owner_id` + `provider_egress_enabled` checks. |
| 7. Fail closed at limits and on the unknown | `holds` | Rejects `incomplete_recipient_profile` (`"unknown"`), missing/expired/duplicate-probe/unregistered-channel O9 receipts, missing segment/exchange, `ExposureEvidence.UNKNOWN`, `unknown_lineage=True`, empty `lineage`, missing repo policy, and payloads `> 32 KiB` (`input_too_large`). |
| 8. What actually left, and to whom | `holds` | `FakeSendPointRunner` pins exact canonical UTF-8 payload bytes at the send point, positive twins verify only sanitized `{"content_kind", "summary_kind", "content"}` leaves, and `_assert_no_internal_metadata` verifies no task/session/owner/repo/checkout/segment/call/receipt/lineage/ref metadata exits. |
| 9. The world outside the daemon | `not applicable` | Explicitly scoped as `fixture` (`FakeSendPointRunner`); no live subprocess or OS host is spawned here (covered by Stream A O9 hardening). |
| 10. Evidence and oracles | `holds` | Oracles derive canonical bytes independently (`expected_outbound_bytes`) from requirement rules rather than module helpers, every exclusion matrix row asserts its own `item_id -> ExclusionReason` and has positive twins, and 5/5 isolated behavioral mutants are killed. |
| 11. The document agrees with itself | `holds` | Byte counts, SHA-256 digests, exclusion reasons, Python 3.14/3.11 test counts (`14 passed`), file line count (`600`), and absence of `docs/superpowers/plans/2026-12-05-sp4-review-promotion.md` on `33f017f` are all verified directly against tool output. |
