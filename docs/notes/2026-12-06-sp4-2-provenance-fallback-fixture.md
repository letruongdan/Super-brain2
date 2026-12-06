# SP4-2 Provenance, Outbound Projection & Fallback Fixture Suite

**Date:** 2026-12-06  
**Baseline:** `33f017fa52f22673f348721e69ae182412123326` (`33f017f`)  
**Scope:** Explicitly scoped as **`fixture`** (`FIXTURE_SCOPE_LABEL = "fixture"`) until SP3 skill store/usage/pin APIs and SP4-1/SP4-3 daemon orchestration integrate.  
**O9 Receipt, Authoritative Provenance & Snapshot Trust Boundaries (`#25` M3, `#41` M5, `#72` M4, `#77` F1/M3, `#83` F1/M2, `#89` F1/M4 & `#108` F1):**  
- `verify_review_profile_receipt` mirrors `review_profile.py` on unkeyed `ReviewHostReceipt` (`src/superbrain/ports/skill_review.py`); SP4-1/SP4-3 runtime must pass `host_receipt` exclusively from the trusted root-owned policy store and supply a finite positive `max_receipt_age_s`.  
- SP4-1/SP4-3 runtime callers must rehydrate authoritative `CaptureEventRecord` revision binding, `ModelExchangeProof` DB origination, and server-recorded `LineageSet` completeness from live SQLite stores at both `prepare_review_job` and `recheck_before_send`/retry (explicitly outside SP4-2 pure-domain `fixture` scope). Additionally, SP4-2 `fixture` scope enforces strict `item.source_ref.digest == actual` at `review_input.py:278,314` because SP3 event->observation derivation schemas do not exist on baseline `33f017f`; SP4-1 cannot pass a differing backing `CaptureEventRecord` `source_ref.digest` through `review_input.py:278,314` unchanged and must extend `ReviewCandidateItem`/digest checks (alongside server-side SQLite event->observation derivation proof) when integrating derived `OBSERVED_HANDOFF_ITEM` projections whose bytes differ from their backing `CaptureEventRecord` (`#83` M2).  
- Because `ReviewPolicyStoreView` is a pure 6-method read Protocol without a snapshot API on baseline `33f017f`, SP4-1/SP4-3 runtime callers must back each individual invocation of `prepare_review_job`, `recheck_before_send`, and standalone `build_skill_review_fallback` with its **own fresh**, internally consistent SQLite read snapshot/transaction (never reusing a preparation snapshot across retries). Concurrency and commit ordering between `recheck_before_send`'s pre-send SQLite read snapshot and concurrent policy commits before `runner.run` / result commit belong to SP4-1/SP4-3 orchestrator reservation/commit locking (`§8.10:898-899`), outside stateless pure-domain SP4-2 `fixture` scope (`#89` M4). For `execute_prepared_review`, runtime callers whose `live.policy_view` is a frozen pre-run snapshot must pass `post_run_policy_view_factory: Callable[[], ReviewPolicyStoreView]` so any post-`runner.run` fallback resolves readable `material_refs` and `manual_submission_enabled` from a fresh snapshot opened *after* `runner.run` returns, while post-run snapshot/read failures preserve `run_result` fail-closed with distinct non-secret `reason="policy_read_failed"` and `diagnostic_code="post_run_policy_read_failed"` (`material_refs=None`, `requires_agent_submission=False`; distinct from explicit `blocked_by_policy` where `diagnostic_code is None`) per `§8.10` & `§14.3:1428-1429` (`#83` F1, `#89` F1, `#108` F1).  
**Specification sources:**
- `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md` (§7.2, §7.4, §8.10, §14.2, §20 cases 88–89, 98)
- `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md` (§3 proposals #1–#4, §4 O9 profiles)
- Coordinator Stream B SP4-2 plan anchors (`#2`, `#28`; note `docs/superpowers/plans/2026-12-05-sp4-review-promotion.md` is not present on baseline `33f017f`)

---

## 1. Owned Deliverables

1. `src/superbrain/domain/improvement/__init__.py` — package re-exports (67 lines; exports `ALLOWED_SUMMARY_KINDS` and 28 prior symbols).
2. `src/superbrain/domain/improvement/_review_models.py` — pure `domain`-layer constants (including `ALLOWED_SUMMARY_KINDS`), enums, detached JSON snapshot/ref/digest/projection helpers (`clone_json`, `decode_verified_json`, `require_event_refs`, `dedup_event_refs` running `require_event_refs` before `dict.fromkeys` per `#108` M1, `profile_digests`, `fingerprint_tokens`, `build_internal_metadata`, `candidate_pool`, `policy_read_failed_fallback`), and value objects (`ReviewCandidateItem` validating `declared_exposure` & detaching `content`; `SelectedReviewItem`, `ReviewJobInternalMetadata`, `SkillReviewFallback`, `OutboundReviewItem`, and `ReviewSendExecutionOutcome` carrying `diagnostic_code: str | None = None` per `#108` F1) extracted per `#28` approval (492 lines `<= 600`; imports only stdlib, `superbrain.core`, and `superbrain.ports`).
3. `src/superbrain/domain/improvement/review_input.py` — pure `domain`-layer provenance selection (`kind == "event"` enforced per `#72` F1; canonical `(source_ref.kind, source_ref.id)` tombstone check alongside `(holder_kind, holder_id)` & lineage per `#83` F2; strict `mx.completed is True` requirement & `appr.approved is True`/`appr.revoked is False` checks per `#89` M3 & `#108` M2; `dedup_event_refs` aligned with `_readable_binding_refs` per `#89` M2 & `#108` M1), immutable pre-ACL content snapshot projection, O9 host receipt verification (huge-int safe per `#41` M4), bounded post-scan confirmation + live pre-send/retry gate (upfront `meta.window_digest` check for both non-empty and empty `job.selected_items` per `#83` M1 & `#89` M1, per-item `item_lineages` per `#77` F3, & strict `StrEnum` `is` identity per `#72` M1 & `#77` F4), `execute_prepared_review` with `post_run_policy_view_factory` preserving `run_result` fail-closed with distinct `policy_read_failed` + `diagnostic_code="post_run_policy_read_failed"` on post-run snapshot/read errors (`#83` F1, `#89` F1, `#108` F1), and fallback builder (`source_window_digest` optional per `#41` M1; 590 lines `<= 600`; re-exports all 29 public symbols cleanly).
4. `tests/support/sp4_review_input_fixtures.py` — synthetic datasets (`excl-after-last-call` unshadowed with `model_io` & `SENT_TO_RECIPIENT` per `#52` M3), requirement-literal outbound oracle (`expected_outbound_bytes`), mutable `FakePolicyStore` (with `unfiltered_approval_override` and `lineage_override`), and `FakeSendPointRunner` (820 lines).
5. `tests/integration/test_sp4_review_input.py` — 18 integration fixture tests covering Datasets 1–3, exclusion matrix + positive twins, drift/retry rechecks, `ModelExchangeProof` segment/profile binding (`#14` F1), unshadowed discard/authority/lineage-ACL guards (`#14` F2), Round-2 `M1`–`M5`, Stage-2 `#25` `F1`–`F6` + `M1`–`M3`, Stage-2 Round-3 `#36` `F1`–`F8` + `M1`, Round-4 `#41` `F1`–`F3` + `M1`–`M4`, Round-5 `#52` `F1`–`F3` + `M1`–`M3`, Round-6 `#72` `F1`–`F2` + `M1`–`M4`, Round-7 `#77` `F1`–`F4` + `M1`–`M3`, Round-8 `#83` `F1`–`F2` + `M1`–`M4`, Round-9 `#89` `F1` + `M1`–`M3`, and Round-10 `#108` `F1` + `M1`–`M2` invariants (3642 lines).
6. `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` — this handoff note + 3-part fix notes (`#14`, `#25`, `#36`, `#41`, `#52`, `#72`, `#77`, `#83`, `#89`, `#108`).

---

## 2. Outbound Canonical Projection, Window Digest Contract & Internal-Only Metadata

Outbound bytes use `superbrain.core.canonical.canonical_json` (`REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"`, `REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"`, bounded by `MAX_REVIEW_OUTBOUND_BYTES = 32768`). Each item projects **only** `{"content_kind", "summary_kind", "content"}`, where `content_kind` comes from `ALLOWED_SOURCE_KINDS` and `summary_kind` is strictly constrained to `ALLOWED_SUMMARY_KINDS = {"user_correction", "user", "assistant", "command_exit", "file_changed", "error"}` (`#36` F2).

**Fallback `source_window_digest` definition (`#14` M1, `#25` M1, `#41` M1):**
- **Pre-job block / zero eligible items** (`gate_reason is not None` before selection, `not selected`, or `_post_scan_confirm` triggers after candidate validation in `prepare_review_job`, or direct `build_skill_review_fallback(..., source_window_digest=None)`): `fail_with_prelim` calls `_readable_binding_refs` **once per call**, computing both `window_digest` (`p_digest`) and `fallback.material_refs` from that single `prelim` tuple so a changing `policy_view` cannot diverge between digest and refs, and then re-checks live `_manual_allowed_for` at fallback emission time (`#36` F6). When all readable items in a binding are eligible (e.g., Dataset 1), pre-job fail and post-selection fail emit the exact same `source_window_digest`. Direct pre-job `build_skill_review_fallback` calls with `source_window_digest=None` compute the canonical digest from the readable binding refs directly.
- **Post-selection** (`input_too_large`, `PreparedReviewJob`, and all `recheck_before_send` / retry failures): `ReviewCandidateItem.__post_init__` and `OutboundReviewItem.__post_init__` detach caller-supplied mutable JSON trees (`clone_json`), and `_evaluate_candidate` freezes an immutable pre-ACL `verified_content_json` snapshot (`bytes`) used by digest verification, internal-token scanning, and `_build_outbound_payload` (`decode_verified_json`) so `item.content` is never re-read after `policy_view` calls (`#52` F2). Outbound candidate selection (`_evaluate_candidate`) requires `item.source_ref.kind == "event"` (`#72` F1) and a verified `ModelExchangeProof` (`mx is not None and mx.completed is True` alongside `segment_id` and complete profile checks; `review_input.py:290-293`, `#89` M3, `#108` M3), deduplicating selected references via `dedup_event_refs` (`require_event_refs` validated before `dict.fromkeys` per `#89` M2 & `#108` M1). Separately, manual fallback `material_refs` (`_readable_binding_refs`, `review_input.py:304-318`) requires `item.source_ref.kind == "event"`, exact 5-tuple binding, and digest integrity, and admits readable local items (e.g. `local_capture` without a `ModelExchangeProof`) governed by ACL/quarantine/tombstone/expiry and live `manual_submission_enabled` (`#108` M3). Across both selection and `_readable_binding_refs`, `_source_access_error` always checks canonical `(source_ref.kind, source_ref.id)` tombstones alongside `(holder_kind, holder_id)` and lineage refs (`#83` F2). `ReviewJobInternalMetadata` binds both aggregate `lineage` union and per-item `(source_ref, lineage)` pairs (`item_lineages`; `#77` F3), while `recheck_before_send` validates `compute_review_window_digest(sel0) == meta.window_digest` upfront for both non-empty and empty `job.selected_items` (`#83` M1, `#89` M1), rebuilds `exp_meta` strictly from validated `rechecked` items via `build_internal_metadata`, and verifies `meta.branch is exp_meta.branch` & `re_sel.branch is selected.branch` (`#77` F4). `prepare_review_job` and `recheck_before_send` both run bounded `_post_scan_confirm(selected, live)` re-checking every selected item's `_authorize_item_policy`, `canonical_json(sel.candidate.content) == sel.verified_content_json`, `manual_submission_enabled`, `post_session_review_enabled`, and (`APPROVED_NEW_RECIPIENT`) `provider_egress_enabled` (`#41` F1, `#52` F1–F2, `#72` M4). `recheck_before_send` enforces exact `job_id` binding (`meta.job_id == live.job_id`; `#41` F3) plus exact projection and internal metadata equality (`#25` F1, `#36` F3). Runtime callers must rehydrate SQLite provenance (`#41` M5), extend `ReviewCandidateItem`/digest checks for derived `OBSERVED_HANDOFF_ITEM` projections whose bytes differ from their backing `CaptureEventRecord` (`#83` M2), use a fresh SQLite snapshot per invocation (`#77` F1), apply SP4-1/SP4-3 orchestrator reservation/commit locking across pre-send snapshot -> `runner.run` -> commit (`#89` M4), and supply `post_run_policy_view_factory` to `execute_prepared_review` when `live.policy_view` is frozen (while post-run snapshot/read failures preserve `run_result` fail-closed via `policy_read_failed_fallback` with `reason="policy_read_failed"`, `diagnostic_code="post_run_policy_read_failed"`, `material_refs=None`, and `requires_agent_submission=False`, distinct from explicit `blocked_by_policy`; `#83` F1, `#89` F1, `#108` F1).

**Internal-only metadata pinned in `ReviewJobInternalMetadata` / `SkillReviewFallback` and forbidden from outbound `summary_kind` & `content`:**
- Identifiers & bindings: `item_id` (`#72` F2), `job_id`, `owner_id`, `repo_id`, `checkout_id`, `task_id`, `session_ref`, `raw_session_id`, `principal_id`, `principal.owner_id`, `machine_id`, `holder_id`
- Provenance pointers & receipts: `source_refs` (`ObjectRef`), `lineage` & `item_lineages` (`LineageRef` `owner_id`, `repo_id`, `source.id`, `source.digest`; `#41` F2, `#77` F3), `content_digest` & `model_exchange.item_digest` (`#77` F2), `internal_receipt_ids` (`served-rcpt-*`, `read-ack-*`, `rcpt-*`), `segment_id` / `session_record.active_segment_id` (`seg-*`; `#52` F3), `completed_model_call_id` (`mcall-*`), `registered_observer_channels`, `host_receipt.{receipt_id, observer_channel_id, receipt_digest, build_digest}` (`#52` F3), `profile_config_digest` (`live.current_fingerprint` & `hr.fingerprint`), non-`"unknown"` `RecipientProfile` digests (`provider_endpoint_digest`, `model_config_digest`, `account_digest`; `#72` F2), `window_digest`, plus all pool/sibling items' provenance tokens (`#25` F3)
- Key/token sanitization (`#14` M3, `#25` F3, `#36` F1, `#41` F2): `_content_carries_internal_ref` scans `item.summary_kind` against `FORBIDDEN_OUTBOUND_CONTENT_KEYS` and token matches using `_live_internal_tokens(live, token_pool)` at both `prepare_review_job` and `recheck_before_send` (where `token_pool` always retains `job.fallback_pool` and `job.selected_items` even if caller passes empty/partial `fallback_candidates`), plus all nested dict keys/strings inside `item.content` (`DERIVED_FIELD_CARRYING_REF`). Note (`#32` deferred minor): substring matching against short IDs fails closed safely here and should be revisited with token-boundary matching at SP4-1 once real production IDs are profiled.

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
| `excl-after-last-call` | `sequence=13 > 12` & `recorded_at > 09:40:00Z` with valid `model_io` + `SENT_TO_RECIPIENT` (`#52` M3, `#72` M3); plus independent seq-only & time-only overrun tests against `last_verified_model_call_seq=10` | `after_last_verified_model_call` | `after_last_verified_model_call` |

---

## 4. Pre-Send / Retry Recheck & Fallback Matrix (`test_runner_drift_before_send_does_not_spawn` & F1/F2 Tests)

All mutations between `prepare_review_job` and `execute_prepared_review` / `recheck_before_send` produce **0 runner invocations**:

| Live Mutation / Condition | `invoked` | `discarded` | Fallback Reason / Blocked Reason | `material_refs` / Outcome Contract |
|---|---:|---:|---|---|
| Profile config digest drift (`pinned_fingerprint` mismatch) | `False` | `False` | `profile_unverified` | Readable refs `(turn-1, obs-2, turn-extra-readable)` (`#77` M2; excludes foreign binding); default `fallback_pool` retains readable local items (`M2`) |
| `ReviewReceiptKind.FIXTURE` receipt passed live | `False` | `False` | `profile_unverified` | Readable refs in exact binding |
| Read ACL revoked on `obs-2` / `turn-1` (initial, retry, or cross-item mid-scan revocation via `#52` F1) or on `LineageRef` source | `False` | `False` | `source_unavailable` (`READ_ACL_DENIED` at prepare) | Excludes ACL-denied ref, keeps still-readable refs; catches cross-item mid-scan revocation of item 1 during item 2 validation (`#52` F1) |
| Digest quarantined on `turn-1` / holder or canonical `(source_ref.kind, source_ref.id)` tombstoned / `item.content` mutated during ACL scan (`#52` F2, `#83` F2) | `False` | `False` | `source_unavailable` | Excludes quarantined/tombstoned/mutated ref; `verified_content_json` prevents mid-ACL smuggling; canonical event tombstone enforced even when `holder_kind`/`holder_id` and lineage differ |
| `post_session_review_enabled = False` (entry gate or mid-evaluation TOCTOU) | `False` | `False` | `post_session_review_disabled` | Readable refs in exact binding (`#41` F1 catches revocation during candidate ACL scan) |
| `manual_submission_enabled = False` (entry gate, mid-evaluation TOCTOU, post-run via `post_run_policy_view_factory`, or fallback builder arg) or store missing/mismatched `owner_id`/`repo_id` | `False` (pre-send) / `True` (post-run fail) | `False` | `blocked_by_policy` (`diagnostic_code=None`) | `material_refs is None`; `"material_refs" not in fallback.to_dict()`; `requires_agent_submission is False`; distinct from `policy_read_failed` (`#25` F5, `#41` F1, `#83` F1, `#108` F1) |
| Post-run snapshot open (`post_run_policy_view_factory` raises/`None`) or policy/ACL/quarantine read error during post-run fallback in `execute_prepared_review` | `True` (`res` preserved) | `False` | `policy_read_failed` (`diagnostic_code="post_run_policy_read_failed"`) | `material_refs is None`; `"material_refs" not in fallback.to_dict()`; `requires_agent_submission is False`; preserves `run_result` for §8.10 accounting while staying distinguishable from `blocked_by_policy` (`#89` F1, `#108` F1) |
| `agent_submitted_skill`, `review_success_marker_set`, `history_unknown_marker_set`, `has_review_material=False`, `session_record` or `live.job_id` binding/principal mismatch | `False` | `True` | `agent_already_submitted_skill` / `review_success_marker_set` / `skill_review_history_unknown` / `no_review_material` / `binding_mismatch` | `fallback is None` (`#41` F3 binds `meta.job_id == live.job_id`) |
| Retry after attempt 1 (`exit_code=1`): approval revoked, approval store returns wrong owner/repo, `provider_egress_enabled=False`, cross-owner/missing/mis-keyed lineage `RepoPolicy`, missing `last_verified_model_call_seq`/`_at` cutoffs, or `ModelExchangeProof` segment/recipient/`completed` bool mismatch | `1` then `False` | `False` | `source_unavailable` | Retry spawn blocked (`invocation_count == 1`); tampered `outbound_payload` or `internal_metadata` (`window_digest` on empty or non-empty `selected_items` even under early gate failures, `source_refs`, `branch`, `lineage`, `item_lineages`, `internal_receipt_ids`) raises `BrainError(INVALID_INPUT)` (`#25` F1, `#36` F3, `#83` M1, `#89` M1/M3) |
| `session_record.state == SessionState.ACTIVE` / `quota_remaining` not strict `int > 0` (`None`/`0.5`/`nan`/`inf`/`bool`/`<=0`) / `accounting_locked = True` / payload `> 32768` bytes / missing or huge `+/-10**400` `max_receipt_age_s` | `False` | `True` (active) / `False` | `session_still_active` / `quota_exhausted` / `accounting_locked` / `input_too_large` / `profile_unverified` | Exact reason & 0 invocations; `32768` UTF-8 bytes allowed vs `32769` `input_too_large`; huge ints return `profile_unverified` cleanly without `OverflowError` (`#25` F4, `#36` F4/F8/M1, `#41` M4) |

---

## 5. Verification & Mutation Receipts (After Final Edit)

1. **Strict TDD RED receipts:**
   - Initial baseline before creating `src/superbrain/domain/improvement/`: `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `EXIT_CODE=2` (`ModuleNotFoundError: No module named 'superbrain.domain.improvement'`, `1 error in 1.44s`).
   - Round-2 RED (`#14` `M3`/`M5`): `1 failed, 7 passed in 0.29s`.
   - Stage-2 Round-2 RED (`#25` `F1`–`F6`, `M1`–`M2`): `2 failed, 8 passed in 0.39s`.
   - Stage-2 Round-3 RED (`#36` `F1`–`F8`, `M1`): `1 failed, 10 passed in 0.61s`.
   - Stage-2 Round-4 RED (`#41` `F1`–`F3`, `M1`–`M4` before `review_input.py` patch): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `4 failed, 8 passed in 0.60s`.
   - Stage-2 Round-5 RED (`#52` `F1`–`F3`, `M1`–`M3` before `_review_models.py`/`review_input.py` patches): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 12 passed in 0.66s` (`AssertionError: acl` on cross-item mid-scan revocation).
   - Stage-2 Round-6 RED (`#72` `F1`–`F2`, `M1`–`M4` before `_review_models.py`/`review_input.py` patches): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 13 passed in 0.60s` (`test_stage2_round6_event_refs_digest_tokens_strenum_and_clone`: non-`"event"` `source_ref.kind` selected).
   - Stage-2 Round-7 RED (`#77` `F1`–`F4`, `M1`–`M3` before `_review_models.py`/`review_input.py` patches): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 14 passed in 0.83s` (`test_stage2_round7_token_digests_item_lineages_and_branch_identity`: excluded sibling `content_digest`/`mx.item_digest` leaked).
   - Stage-2 Round-8 RED (`#83` `F1`–`F2`, `M1` before `review_input.py` patch): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 15 passed in 0.87s` (`test_stage2_round8_post_run_snapshot_tombstone_and_early_window_digest`: `TypeError: execute_prepared_review() got an unexpected keyword argument 'post_run_policy_view_factory'`).
   - Stage-2 Round-9 RED (`#89` `F1`, `M1`–`M3` before `_review_models.py`/`review_input.py` patches): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `1 failed, 16 passed in 0.49s` (`test_stage2_round9_execution_accounting_empty_dedup_and_bool`: `BrainError: invalid_input: post-run policy view factory returned None` unwinding `execute_prepared_review` and discarding `res`).
   - Stage-2 Round-10 RED (`#108` `F1`, `M1`–`M2` before `_review_models.py`/`review_input.py` patches): `.venv\Scripts\pytest.exe -q tests/integration/test_sp4_review_input.py` -> `2 failed, 16 passed in 0.63s` (`AttributeError: 'ReviewSendExecutionOutcome' object has no attribute 'diagnostic_code'`).
2. **Static & Architecture Gates (after final code & doc edit):**
   - `src/` line counts: `__init__.py` = `67`, `_review_models.py` = `492`, `review_input.py` = `590` (all `<= 600` architecture limit).
   - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!`
   - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 572 source files`
   - `.venv\Scripts\lint-imports.exe` -> `Analyzed 279 files, 1888 dependencies. Contracts: 2 kept, 0 broken.`
3. **Python 3.14.3 GREEN (`.venv`, `superbrain.__file__` in workspace `src\superbrain\__init__.py`):**
   - `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_input.py` -> `27 passed` (`9` architecture + `18` SP4-2 integration tests).
4. **Python 3.11.9 GREEN (`venv311` with `PYTHONPATH=<ws>\src;<ws>`):**
   - `superbrain.__file__` resolved to `<ws>\src\superbrain\__init__.py` -> `27 passed`.
5. **Isolated Temp-Copy Behavioral Mutation Kills (`76/76 KILLED + 3 retry-only kills`):**
   - All prior `72/72 + 3 retry-only` (`drop_session_filter`, `drop_account_identity_check`, `drop_lineage_egress_check`, `leak_material_refs_under_manual_disabled`, `drop_pre_send_source_recheck`, `drop_mx_segment_binding` + retry-only, `drop_mx_recipient_binding` + retry-only, `drop_has_review_material`, `drop_history_unknown`, `drop_session_record_binding`, `drop_approval_owner_repo`, `drop_lineage_owner_match` + retry-only, `drop_lineage_acl`, `drop_summary_kind_scan`, `drop_resend_unknown_lineage`, `drop_pre_send_payload_projection_check`, `drop_own_repo_in_lineage_check`, `drop_resend_lineage_policy_check`, `drop_live_and_sibling_tokens`, `allow_none_quota_remaining`, `trust_caller_manual_flag_in_fallback`, `double_read_prelim_in_prepare`, `drop_fallback_pool_from_recheck_tokens`, `drop_summary_kind_allowlist`, `drop_internal_metadata_source_refs_check`, `drop_internal_metadata_lineage_branch_receipts_check`, `allow_none_max_receipt_age_s`, `allow_none_model_call_cutoffs`, `use_stale_manual_in_fail_with_prelim`, `drop_repo_id_match_in_verified_policy`, `allow_non_int_quota`, `off_by_one_32k_limit`, `drop_prepare_post_eval_policy_block`, `drop_recheck_post_eval_policy_block`, `drop_lineage_owner_repo_tokens`, `drop_recheck_job_id_binding`, `drop_ttl_overflow_guard`, `drop_post_scan_item_auth`, `reread_mutable_content_in_outbound`, `drop_content_mutation_confirm`, `drop_candidate_content_clone`, `drop_outbound_content_clone`, `drop_build_digest_token`, `drop_active_segment_id_token`, `drop_declared_exposure_validation`, `drop_runtime_exposure_fallback`, `drop_model_call_seq_cutoff`, `drop_model_call_time_cutoff`, `drop_event_kind_in_eval`, `drop_event_kind_in_readable_refs`, `drop_event_kind_in_window_digest`, `drop_event_kind_in_models`, `drop_item_id_token`, `drop_profile_digests_token`, `drop_config_digest_token`, `use_strenum_eq_instead_of_is`, `use_strenum_in_for_session_state`, `drop_post_scan_own_egress_recheck`, `drop_item_content_digest_token`, `drop_mx_item_digest_token`, `drop_item_lineages_equality_check`, `drop_selected_branch_type_check`, `drop_metadata_branch_type_check`, `use_strenum_ne_for_selected_branch`, `use_eq_for_meta_branch_check`, `drop_post_run_policy_view_factory`, `drop_source_ref_tombstone_in_access_error`, `drop_early_window_digest_check`, `drop_post_run_fallback_exception_guard`, `drop_dedup_event_refs_in_prepare`, `drop_dedup_event_refs_in_recheck`, `use_truthy_mx_completed`)
   - **Stage-2 Round-10 (`#108`) new mutant kills (`4/4`):**
     - `drop_policy_read_failed_diagnostic`: killed (`2 failed, 16 passed in 0.37s`)
     - `dedup_before_require_event_refs`: killed (`1 failed, 17 passed in 0.66s`)
     - `use_truthy_appr_approved`: killed (`1 failed, 17 passed in 0.34s`)
     - `use_truthy_appr_revoked`: killed (`1 failed, 17 passed in 0.31s`)

---

## 6. Overall 11-Lens Check (`skills/review-lens/SKILL.md`)

| Lens | Status | Check / Rationale |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `execute_prepared_review` wraps post-run snapshot opening and `_fb(...)` fallback construction so once `runner.run` has returned `res` (`spawned`, `timed_out`, `exit_code`), snapshot/read failures preserve `res` for `§8.10` accounting while emitting fail-closed `policy_read_failed_fallback` (`reason="policy_read_failed"`, `diagnostic_code="post_run_policy_read_failed"`, `material_refs=None`, `#89` F1, `#108` F1); multi-step DB persistence stays outside pure-domain `fixture` scope. |
| 2. Restore, rollback and migration rewind state | `holds` | Rewound/revoked/expired (`now >= expires_at`) approvals, missing/cross-owner/mis-keyed lineage `RepoPolicy`, `history_unknown_marker_set`, drifted `pinned_fingerprint`, and reopened/active `SessionRecord.state` fail closed on prepare and live retry with 0 spawns. |
| 3. Old binaries, old data, version fences | `holds` | `verify_review_profile_receipt` pins `REVIEW_HOST_RECEIPT_SCHEMA_VERSION`, `ReviewReceiptKind.NATIVE`, digest verification, and `window_digest` `schema_version = 1`; `recheck_before_send` pins exact `outbound_payload` projection equality; `ReviewSendExecutionOutcome.diagnostic_code = None` stays backwards compatible. |
| 4. Every path to the same invariant | `fixed here` | `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` share `_check_live_execution_gates`, `_post_scan_confirm`, `_authorize_item_policy`, `_source_access_error` (`#83` F2), `_evaluate_candidate`, `_lineage_policies_valid`, `_get_verified_repo_policy`, `_build_outbound_payload`, `build_internal_metadata`, `_build_fallback_from_refs`, `_live_internal_tokens`, `candidate_pool`, and `dedup_event_refs` (`require_event_refs` enforced before `dict.fromkeys`; `#89` M2, `#108` M1); `recheck_before_send` validates `meta.window_digest` upfront for both non-empty and empty `job.selected_items` (`#83` M1, `#89` M1); `execute_prepared_review` uses `post_run_policy_view_factory` + `policy_read_failed_fallback` (`#83` F1, `#89` F1, `#108` F1); and strict bool/enum identity guards cover `mx.completed is True`, `appr.approved is True`, `appr.revoked is False`, `declared_exposure`, `SessionState`, and `ReviewSendBranch`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Enforces required finite positive `max_receipt_age_s` (overflow-safe), required `last_verified_model_call_seq` (`int > 0`) & `last_verified_model_call_at` UTC cutoffs, `expires_at <= now`, `quota_remaining` strict `int > 0`, `accounting_locked`, single-pass `_readable_binding_refs`, pre-ACL `verified_content_json` snapshot (`#52` F2), `_post_scan_confirm` (`#41` F1, `#52` F1–F2, `#72` M4), fresh per-invocation SQLite snapshot boundary (`#77` F1), `post_run_policy_view_factory` (`#83` F1), and clarifies SP4-1/SP4-3 orchestrator reservation/commit locking scope (`§8.10:898-899`; `#89` M4). |
| 6. Authority, identity and scope | `fixed here` | Pins 4-tuple binding, `SessionRecord`, `meta.job_id == live.job_id`, upfront `meta.window_digest` even on empty selections (`#89` M1), canonical `(source_ref.kind, source_ref.id)` tombstone check (`#83` F2), `source_ref.kind == "event"` (`#72` F1), `dedup_event_refs` (`#89` M2, `#108` M1), full `RecipientProfile.segment_key()`, `NewRecipientApproval` `(owner_id, repo_id)`, `_get_verified_repo_policy`, `(item.owner_id, item.repo_id)` in `item.lineage`, per-item `item_lineages`, `ALLOWED_SUMMARY_KINDS`, strict bool/enum identity (`mx.completed`, `appr.approved`, `appr.revoked`, `ExposureEvidence`, `SessionState`, `ReviewSendBranch`), and explicit SP4-1 snapshot/locking/derivation boundaries (`#83` F1/M2, `#89` M4). |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects `quota_remaining` non-`int`/`None`/`<=0`, `max_receipt_age_s` `None`/non-finite/`<=0`/huge `int` overflow, `None` model-call cutoffs, untrusted `summary_kind`, non-`"event"` or unhashable `source_ref` (`BrainError(INVALID_INPUT)` before `dict.fromkeys`; `#108` M1), non-`bool` truthy/falsy `mx.completed`/`approved`/`revoked` (`#89` M3, `#108` M2), plain-string `StrEnum` bypasses, missing/mis-keyed `RepoPolicy`, incomplete profiles, `unknown_lineage`/missing own-repo lineage on both branches, mid-scan content/policy drift, failed/None `post_run_policy_view_factory` or `_fb` reads returning distinct `policy_read_failed` + `post_run_policy_read_failed` (`#108` F1), tampered upfront `meta.window_digest` (`#89` M1), and UTF-8 payloads `> 32768` bytes. |
| 8. What actually left, and to whom | `fixed here` | Outbound payload builds solely from pre-ACL `verified_content_json` (`clone_json` + `decode_verified_json`) and schema-allowlisted `ALLOWED_SUMMARY_KINDS`; `_source_access_error` tombstones primary `(source_ref.kind, source_ref.id)` alongside holder/lineage; `recheck_before_send` verifies upfront `meta.window_digest`, `outbound_payload`, `internal_metadata`, `job_id`, and `_post_scan_confirm` against `rechecked`; `_live_internal_tokens` bans item/binding/digest/fingerprint/receipt tokens; failed post-run fallback snapshot reads never leak `material_refs` (`policy_read_failed`, `None`, `False`, static `diagnostic_code`). |
| 9. The world outside the daemon | `fixed here` | `execute_prepared_review` isolates SQLite snapshot locks / I/O faults after `runner.run` returns `res` (`post_run_policy_view_factory` + `policy_read_failed_fallback`, distinguishing transient/corrupt I/O errors from intentional policy denial per `§14.3:1428-1429`; `#108` F1); live OS subprocesses and commit locks remain scoped to Stream A O9 and SP4-1/SP4-3 orchestration (`#89` M4). |
| 10. Evidence and oracles | `fixed here` | 12-combo post-run failure matrix + `QuarantineErrStore` + `ToggleFailRunner` vs genuine `manual_submission=False`/missing `RepoPolicy` controls (`#108` F1), unhashable `source_ref` probes (`#108` M1), independent `appr.approved`/`appr.revoked` non-bool bypass probes + positive twin (`#108` M2), empty `selected_items` & duplicate-ref probes (`#89` M1–M2), Round-10 RED (`2 failed, 16 passed in 0.63s`) -> GREEN (`27 passed` Py3.14 & Py3.11), and `76/76 + 3 retry-only` isolated behavioral mutants killed. |
| 11. The document agrees with itself | `fixed here` | `_review_models.py` (`492L`), `review_input.py` (`590L <= 600`), `__init__.py` (`67L`), `sp4_review_input_fixtures.py` (`820L`), `test_sp4_review_input.py` (`3642L`, `18` tests), §2:34 distinguishes `mx.completed is True` outbound requirement from manual `local_capture` fallback refs (`#108` M3), `#83` M2 & `#89` M4 scope boundaries reconciled cleanly, and full 3-part fix notes recorded for `#14`, `#25`, `#36`, `#41`, `#52`, `#72`, `#77`, `#83`, `#89`, and `#108`. |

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


---

## 9. Stage-2 Round-3 Codex Finding Remediation Notes (3-Part Fix Notes for `#36`)

### Round-3 F1 (`Important` — Lens 4 & 8: `fallback_candidates` Must Not Override Token-Scan Pool)
1. **Invariant:** Every pre-send and retry recheck must exclude provenance tokens across the full prepared candidate window regardless of caller-supplied `fallback_candidates`.
2. **Sibling sweep:** Checked `recheck_before_send`, `execute_prepared_review`, `prepare_review_job` (uses full `ordered`), and `_live_internal_tokens`; separated `pool = _pool(job, fallback_candidates)` (fallback ref assembly only) from `token_pool = (*job.fallback_pool, *(s.candidate for s in job.selected_items), *(fallback_candidates or ()))` passed to `_live_internal_tokens` in `recheck_before_send`. Added empty `[]` and partial `[items[0]]` `fallback_candidates` leak + clean positive tests; killed `drop_fallback_pool_from_recheck_tokens`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure pre-send gate on prepared in-memory job. |
| 2. Restore, rollback and migration rewind state | `holds` | Prepared `fallback_pool` tokens stay active across serialized/reopened retries. |
| 3. Old binaries, old data, version fences | `holds` | Falls back cleanly to `selected_items` even if manual `PreparedReviewJob` omits `fallback_pool`. |
| 4. Every path to the same invariant | `fixed here` | Both `recheck_before_send` and `execute_prepared_review` enforce `token_pool` regardless of `fallback_candidates`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Token extraction runs synchronously before payload verification or spawn. |
| 6. Authority, identity and scope | `holds` | Separates caller-scoped fallback material presentation (`pool`) from security provenance filtering (`token_pool`). |
| 7. Fail closed at limits and on the unknown | `holds` | Any matched token fails closed (`source_unavailable`) with 0 runner spawns. |
| 8. What actually left, and to whom | `fixed here` | Sibling tokens cannot leak even when caller passes `fallback_candidates=[]`. |
| 9. The world outside the daemon | `not applicable` | Fake send-point runner only. |
| 10. Evidence and oracles | `fixed here` | Observed Stage-2 Round-3 RED (`True is False`) -> GREEN + killed `drop_fallback_pool_from_recheck_tokens`. |
| 11. The document agrees with itself | `fixed here` | Documented in §2 and §5. |

### Round-3 F2 (`Important` — Lens 6 & 8: Server Schema Allowlist for `summary_kind`)
1. **Invariant:** Every outbound field value must come either from digest-verified `content` or from a server-defined schema label allowlist.
2. **Sibling sweep:** Added `ALLOWED_SUMMARY_KINDS = frozenset({"user_correction", "user", "assistant", "command_exit", "file_changed", "error"})` in `_review_models.py` (exported in `review_input.py` and `__init__.py`); enforced `item.summary_kind not in ALLOWED_SUMMARY_KINDS` alongside `ALLOWED_SOURCE_KINDS` in `_evaluate_candidate` *after* `has_ref` (`DERIVED_FIELD_CARRYING_REF`) so token/forbidden-key leaks remain independently classified while untrusted `summary_kind` labels fail closed (`DISALLOWED_CONTENT_KIND` / `source_unavailable`); checked `_readable_binding_refs` (local agent `ObjectRef`s only, never sent outbound) and `_build_outbound_payload`. Added untrusted `summary_kind` tests on `RESEND`, `APPROVED_NEW_RECIPIENT`, and `recheck_before_send`; killed `drop_summary_kind_allowlist`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure outbound field validation. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-checked on retry inside `recheck_before_send`. |
| 3. Old binaries, old data, version fences | `holds` | Constrains serialized `summary_kind` strings to fixed v1 schema labels. |
| 4. Every path to the same invariant | `fixed here` | Shared `_evaluate_candidate` governs `prepare_review_job` (`RESEND` + new-recipient) and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Runs inside bounded candidate validation pass. |
| 6. Authority, identity and scope | `fixed here` | Caller cannot inject arbitrary `"system"` or `"prompt_override"` roles into prompt JSON. |
| 7. Fail closed at limits and on the unknown | `holds` | Any unrecognized `summary_kind` returns `DISALLOWED_CONTENT_KIND` / `source_unavailable`. |
| 8. What actually left, and to whom | `fixed here` | Outbound items contain strictly allowlisted `content_kind` + `summary_kind` + digest-verified `content`. |
| 9. The world outside the daemon | `not applicable` | Pure domain allowlist + fake runner. |
| 10. Evidence and oracles | `fixed here` | Verified negative cases on both branches + retry tampering + killed `drop_summary_kind_allowlist`. |
| 11. The document agrees with itself | `fixed here` | Documented in §1, §2, and §5. |

### Round-3 F3 (`Important` — Lens 6 & 8: `internal_metadata` Verification Against `selected_items`)
1. **Invariant:** The internal Job/ProviderInvocation metadata verified at send time must match the exact `source_refs`, `lineage`, `branch`, and `internal_receipt_ids` of the payload's `selected_items`.
2. **Sibling sweep:** Extracted shared `_build_internal_metadata(live, selected, win_digest)` used by `prepare_review_job` and `recheck_before_send`; verified `(meta.source_refs, meta.branch, meta.lineage, meta.internal_receipt_ids) == (exp_meta.source_refs, exp_meta.branch, exp_meta.lineage, exp_meta.internal_receipt_ids)` in `recheck_before_send`, raising `BrainError(INVALID_INPUT)` on drift; checked `execute_prepared_review` (gates all sends via `recheck_before_send`). Added 4 tamper tests at both send and retry; killed `drop_internal_metadata_source_refs_check` and `drop_internal_metadata_lineage_branch_receipts_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory pre-send verification; raises `INVALID_INPUT` prior to runner execution. |
| 2. Restore, rollback and migration rewind state | `holds` | Detects stale or drifted metadata on restored/rehydrated `PreparedReviewJob` objects. |
| 3. Old binaries, old data, version fences | `holds` | Pins full metadata consistency alongside `outbound_payload` & `window_digest`. |
| 4. Every path to the same invariant | `fixed here` | Single `_build_internal_metadata` builder shared between job creation and send-time check. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Verified prior to invoking `runner.run`. |
| 6. Authority, identity and scope | `fixed here` | Guarantees internal `lineage`, `branch`, `source_refs`, and `internal_receipt_ids` audit what is actually sent. |
| 7. Fail closed at limits and on the unknown | `holds` | Any metadata tamper raises `BrainError(INVALID_INPUT)` with 0 spawns. |
| 8. What actually left, and to whom | `fixed here` | Outbound send and internal audit record cannot diverge. |
| 9. The world outside the daemon | `not applicable` | Fake send-point runner only. |
| 10. Evidence and oracles | `fixed here` | All 4 metadata tamper probes verified at initial send & retry + 2 new mutants killed. |
| 11. The document agrees with itself | `fixed here` | Documented in §2, §4, and §5. |

### Round-3 F4 (`Important` — Lens 5 & 7: Require Finite Positive `max_receipt_age_s`)
1. **Invariant:** Headless review preparation and pre-send recheck must require a finite positive `max_receipt_age_s` and fail closed (`receipt_expired` / `profile_unverified`) whenever the TTL is `None`, non-finite, bool, or `<= 0`.
2. **Sibling sweep:** Checked `verify_review_profile_receipt`, `_check_live_execution_gates` (`prepare_review_job` & `recheck_before_send`), and `ReviewLiveContext` (`max_receipt_age_s: float | None = None` kept as dataclass default so callers omitting it still hit fail-closed domain `receipt_expired` / `profile_unverified`); aligned `age > max_age_s` exact boundary (`age == max_age_s` valid, matching `review_profile.py`). Added `None`, `NaN`, `inf`, `0.0`, `-5.0`, `True`, `600.0` (allowed) vs `599.9` (`expired`) tests; killed `allow_none_max_receipt_age_s`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless O9 receipt age verification. |
| 2. Restore, rollback and migration rewind state | `holds` | Stale cached receipts fail closed after TTL expiry or missing TTL config. |
| 3. Old binaries, old data, version fences | `holds` | Contexts omitting `max_receipt_age_s` cannot bypass freshness check. |
| 4. Every path to the same invariant | `holds` | Direct `verify_review_profile_receipt`, `prepare_review_job`, and `recheck_before_send` all use one guard. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Rejects `None`, `NaN`, `inf`, `<=0`, `bool`; verifies `age == max_age_s` exact boundary. |
| 6. Authority, identity and scope | `holds` | Works together with `host_receipt` trusted policy-store boundary (`#25` M3). |
| 7. Fail closed at limits and on the unknown | `fixed here` | Missing/invalid TTL fails closed (`receipt_expired` -> `profile_unverified`, 0 spawns). |
| 8. What actually left, and to whom | `holds` | 0 spawns when receipt freshness cannot be verified. |
| 9. The world outside the daemon | `not applicable` | Pure timestamp comparison. |
| 10. Evidence and oracles | `fixed here` | Tested all invalid TTL forms + exact `600.0`/`599.9` boundaries + killed `allow_none_max_receipt_age_s`. |
| 11. The document agrees with itself | `fixed here` | Aligns code behavior with `#25` M3 docstring contract; recorded in §4–§6. |

### Round-3 F5 (`Important` — Lens 5 & 7: Require Verified Model-Call Sequence & UTC Cutoffs)
1. **Invariant:** Every candidate item must be bounded against both verified model-call sequence and UTC timestamp cutoffs; missing or non-positive cutoffs on `ReviewLiveContext` must fail closed rather than setting `after = False`.
2. **Sibling sweep:** Updated `after` computation in `_evaluate_candidate` (`seq_cut is None or type(seq_cut) is not int or seq_cut <= 0 or item.sequence > seq_cut or at_cut is None or parse_utc(item.recorded_at) > parse_utc(at_cut)`); checked `prepare_review_job`, `recheck_before_send` (re-evaluates every candidate on retry), `_readable_binding_refs` (local readable fallback refs intentionally remain available when `no_eligible_material` fires), and `sp4_review_input_fixtures.make_live_context`. Added `None`/partial/`0` cutoff tests + exact boundary twin; killed `allow_none_model_call_cutoffs`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure candidate cutoff evaluation. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-evaluated on retry if session/cutoff state resets or goes missing. |
| 3. Old binaries, old data, version fences | `holds` | Legacy contexts lacking either cutoff fail closed (`AFTER_LAST_VERIFIED_MODEL_CALL`). |
| 4. Every path to the same invariant | `holds` | Both prepare and retry route through `_evaluate_candidate`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Requires both positive `int` sequence cutoff and UTC timestamp cutoff; pins exact `<=` boundary. |
| 6. Authority, identity and scope | `holds` | Unbounded late session events cannot escape into outbound payload. |
| 7. Fail closed at limits and on the unknown | `fixed here` | `None` seq/timestamp or `seq <= 0` fails closed with `no_eligible_material` / `source_unavailable`. |
| 8. What actually left, and to whom | `holds` | 0 spawns & 0 bytes sent when cutoffs are missing. |
| 9. The world outside the daemon | `not applicable` | Pure cutoff gate. |
| 10. Evidence and oracles | `fixed here` | Tested both/single/`0` cutoffs at prepare & retry + exact boundary + killed `allow_none_model_call_cutoffs`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §4, §5, and §6. |

### Round-3 F6 (`Important` — Lens 4 & 5: Re-Verify Live `manual_submission_enabled` at Fallback Emission)
1. **Invariant:** Every fallback output path must evaluate live `manual_submission_enabled` (`_manual_allowed_for`) at fallback emission time so policy revocation during candidate filtering or ref collection still strips `material_refs` and sets `blocked_by_policy`.
2. **Sibling sweep:** Updated `fail_with_prelim` in `prepare_review_job` to call `_manual_allowed_for` *after* `_readable_binding_refs` (`manual and live_manual`, propagating `fb.reason` to `ReviewPreparationOutcome.blocked_reason`), updated `input_too_large` & `recheck_before_send` `fail` to use `fb.reason` (`_fb` -> `build_skill_review_fallback`), and updated `build_skill_review_fallback` to re-check `_manual_allowed_for` *after* `_readable_binding_refs` (`post_manual`) before emitting `material_refs`; verified `execute_prepared_review` post-spawn path already uses `_fb`. Added `RevokingDuringRefsPolicyView` test across gate, zero-eligible, `input_too_large`, and direct fallback; killed `use_stale_manual_in_fail_with_prelim`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory fallback construction; no multi-step durable state. |
| 2. Restore, rollback and migration rewind state | `holds` | Mid-call policy revocation suppresses `material_refs` cleanly. |
| 3. Old binaries, old data, version fences | `holds` | Caller `manual=True` boolean never overrides post-refs policy revocation. |
| 4. Every path to the same invariant | `fixed here` | `fail_with_prelim`, `input_too_large`, `recheck_before_send`, `execute_prepared_review`, and `build_skill_review_fallback` all re-check live policy. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Eliminates TOCTOU window between initial gate check, ref ACL scan, and fallback emission while keeping `#25` M1 single-pass `prelim`. |
| 6. Authority, identity and scope | `holds` | Disabled manual submission guarantees `material_refs is None` and `requires_agent_submission=False`. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing/disabled repo policy returns `blocked_by_policy`. |
| 8. What actually left, and to whom | `holds` | `"material_refs"` key omitted from `SkillReviewFallback.to_dict()`. |
| 9. The world outside the daemon | `not applicable` | Fixture proxy store only. |
| 10. Evidence and oracles | `fixed here` | Tested mid-scan revocation across all 4 paths + killed `use_stale_manual_in_fail_with_prelim`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §2, §5, and §6. |

### Round-3 F7 (`Important` — Lens 6: Verify Both `owner_id` AND `repo_id` on `RepoPolicy`)
1. **Invariant:** Every `RepoPolicy` returned by `get_repo_policy(repo_id)` must match both the expected `owner_id` and exact `repo_id` it is queried to govern.
2. **Sibling sweep:** Added single shared `_get_verified_repo_policy(policy_view, *, owner_id, repo_id)` enforcing `policy is not None and policy.repo_id == repo_id and policy.owner_id == owner_id`, and routed every `get_repo_policy` lookup (`_manual_allowed_for` and both `own_rp` + `rp` in `_lineage_policies_valid`) through it; checked `_check_new_recipient_lineage` (already checks both `(appr.owner_id, appr.repo_id)` on `NewRecipientApproval`). Added mis-keyed `RepoPolicy.repo_id` tests for `prepare_review_job`, `build_skill_review_fallback`, and secondary lineage `RESEND`; killed `drop_repo_id_match_in_verified_policy`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Read-only policy verification helper. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-checked live on every prepare, send, retry, and fallback call. |
| 3. Old binaries, old data, version fences | `holds` | Corrupt/mis-keyed policy records fail closed. |
| 4. Every path to the same invariant | `fixed here` | All `get_repo_policy` call sites consolidated into `_get_verified_repo_policy`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checked synchronously at gate and lineage checks. |
| 6. Authority, identity and scope | `fixed here` | Mis-keyed same-owner `RepoPolicy` cannot authorize manual submission or lineage egress/resend. |
| 7. Fail closed at limits and on the unknown | `holds` | Returns `blocked_by_policy` or `FORBIDDEN_LINEAGE_SOURCE`. |
| 8. What actually left, and to whom | `holds` | 0 outbound sends and `material_refs=None` on mis-keyed manual policy. |
| 9. The world outside the daemon | `not applicable` | Fixture policy store only. |
| 10. Evidence and oracles | `fixed here` | Added mis-keyed primary & secondary repo tests + killed `drop_repo_id_match_in_verified_policy`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §4–§6. |

### Round-3 F8 (`Important` — Lens 7: Strict `int` Validation for `quota_remaining`)
1. **Invariant:** Only a strict positive `int` `quota_remaining` (`type(q) is int and q > 0`) may authorize job preparation or send execution.
2. **Sibling sweep:** Updated `quota_bad` in `_check_live_execution_gates` (`live.quota_remaining is None or type(live.quota_remaining) is not int or live.quota_remaining <= 0`); checked `ReviewLiveContext` (left `quota_remaining` field type-compatible so callers hitting domain gates fail closed to `"quota_exhausted"` instead of crashing prior to fallback), `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review`. Added `0.5`, `float("nan")`, `float("inf")`, `True`, `False` tests at prepare & retry; killed `allow_non_int_quota`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless quota gate check. |
| 2. Restore, rollback and migration rewind state | `holds` | Corrupted/missing quota after restore fails closed cleanly. |
| 3. Old binaries, old data, version fences | `holds` | Rejects float/bool encodings of quota safely. |
| 4. Every path to the same invariant | `holds` | Prepare and send/retry share `_check_live_execution_gates`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checked prior to O9 verification or spawn. |
| 6. Authority, identity and scope | `holds` | Emits normal `manual_submission` fallback alongside `quota_exhausted`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects `0.5`, `NaN`, `inf`, `bool`, `None`, and `<= 0` with `quota_exhausted`. |
| 8. What actually left, and to whom | `holds` | 0 spawns when quota is malformed or exhausted. |
| 9. The world outside the daemon | `not applicable` | Fixture context & fake runner. |
| 10. Evidence and oracles | `fixed here` | All 5 malformed quota probes pass at prepare & retry + killed `allow_non_int_quota`. |
| 11. The document agrees with itself | `fixed here` | Updated §4–§6. |

### Round-3 M1 (`Minor` — Lens 10: Literal `32 * 1024` & Multi-Byte UTF-8 Canonical Boundary)
1. **Invariant:** Oversize payload tests must pin the literal `32 * 1024` byte bound from §8.10 and prove UTF-8 byte counting (not Python string length) at both exact `32768` allowed and `32769` `input_too_large`.
2. **Sibling sweep:** Removed `MAX_REVIEW_OUTBOUND_BYTES` import from `tests/integration/test_sp4_review_input.py`, switched line 651 to literal `32 * 1024`, added exact `32768` allowed vs `32769` rejected test using 2-byte UTF-8 `"é"` (where character count `<` byte count), checked `tests/support/sp4_review_input_fixtures.py` (already uses literal `32 * 1024` from `#25` M2), and killed `off_by_one_32k_limit`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Test oracle & boundary check only. |
| 2. Restore, rollback and migration rewind state | `not applicable` | Pure test boundary check (does not alter persistent state). |
| 3. Old binaries, old data, version fences | `holds` | Pins §8.10 v1 32 KiB wire cap independently of production constant. |
| 4. Every path to the same invariant | `holds` | Both `prepare_review_job` and `recheck_before_send` check `len(...) > MAX_REVIEW_OUTBOUND_BYTES`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Exact `32768` allowed vs `32769` blocked boundary verified with multi-byte UTF-8. |
| 6. Authority, identity and scope | `not applicable` | Test oracle cap (no auth logic). |
| 7. Fail closed at limits and on the unknown | `fixed here` | 1 extra UTF-8 byte (`32769`) fails closed (`input_too_large`, 0 spawns). |
| 8. What actually left, and to whom | `holds` | Exact `32768`-byte payload captured cleanly by `FakeSendPointRunner`. |
| 9. The world outside the daemon | `not applicable` | Fake runner captures UTF-8 bytes directly. |
| 10. Evidence and oracles | `fixed here` | Independent literal oracle + exact multi-byte UTF-8 boundary + killed `off_by_one_32k_limit`. |
| 11. The document agrees with itself | `fixed here` | Documented in §1, §4, and §5. |


---

## 10. Stage-2 Round-4 Codex Finding Remediation Notes (3-Part Fix Notes for `#41`)

### Round-4 F1 (`Important` — Lens 5 & 8: Post-Evaluation Live Policy Recheck in `prepare_review_job` & `recheck_before_send`)
1. **Invariant:** Every prepared job and pre-send/retry send admission must re-verify live `post_session_review_enabled` and `manual_submission_enabled` after candidate validation reads `policy_view` before returning a job or authorizing `runner.run`.
2. **Sibling sweep:** Added `_post_eval_policy_block(live)` invoked right after candidate evaluation in `prepare_review_job` (before job creation, routing through `fail_with_prelim` which also checks post-refs `_manual_allowed_for`) AND right before authorizing send in `recheck_before_send` (routing through `fail`, after payload/metadata tamper verification so `INVALID_INPUT` still takes precedence over policy drift); checked `input_too_large` & `execute_prepared_review` post-spawn fallback (both route through `_fb` -> `build_skill_review_fallback`, which re-checks `_manual_allowed_for` pre- and post-refs). Added `MidEvalRevokingPolicyView` tests covering both `post_session_review_enabled` and `manual_submission_enabled` revocation during `has_read_acl` on prepare and retry; killed `drop_prepare_post_eval_policy_block` and `drop_recheck_post_eval_policy_block`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory preparation/recheck gates with no persistent state writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Live policy downgrade mid-evaluation immediately suppresses job creation and runner spawns. |
| 3. Old binaries, old data, version fences | `holds` | Fallback window digests & `material_refs` semantics stay consistent across initial and post-eval blocks. |
| 4. Every path to the same invariant | `fixed here` | `_post_eval_policy_block` protects both `prepare_review_job` and `recheck_before_send`; `_fb` protects `input_too_large` & post-spawn paths. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Eliminates post-entry TOCTOU revocation window during multi-item `has_read_acl` scans. |
| 6. Authority, identity and scope | `holds` | Verifies `owner_id` & `repo_id` via `_get_verified_repo_policy` on post-eval recheck too. |
| 7. Fail closed at limits and on the unknown | `holds` | Emits `post_session_review_disabled` (with readable refs) or `blocked_by_policy` (`material_refs=None`). |
| 8. What actually left, and to whom | `fixed here` | 0 runner invocations and 0 bytes sent when policy revokes during candidate ACL validation. |
| 9. The world outside the daemon | `not applicable` | Fake policy view and `FakeSendPointRunner` only. |
| 10. Evidence and oracles | `fixed here` | Observed Round-4 RED (`PreparedReviewJob ... is None`) -> GREEN + killed both post-eval block mutants. |
| 11. The document agrees with itself | `fixed here` | Recorded in §2, §4, and §5. |

### Round-4 F2 (`Important` — Lens 8: Per-`LineageRef` `owner_id`/`repo_id` & Item Binding Tokens)
1. **Invariant:** All internal binding and inherited lineage identifiers (including each `LineageRef`'s `owner_id` and `repo_id`) must be excluded from outbound `summary_kind` and nested `content` keys/values on both send branches.
2. **Sibling sweep:** Extended `_item_internal_tokens` with `(item.owner_id, item.repo_id, item.checkout_id, item.task_id, item.holder_id or "")` and per-`LineageRef` `(r.owner_id, r.repo_id, r.source.id, r.source.digest)` alongside `source_ref`, `session_ref`, `internal_receipt_ids`, `segment_id`, and `completed_model_call_id`; verified `_live_internal_tokens` feeds `_content_carries_internal_ref` identically at `prepare_review_job` (`ordered`) and `recheck_before_send` (`token_pool` retaining `job.fallback_pool` + `selected_items` even when `fallback_candidates=[]`); checked `_readable_binding_refs` (local agent `ObjectRef`s only). Added inherited lineage token leak tests across `RESEND`, `APPROVED_NEW_RECIPIENT`, and `recheck_before_send(..., fallback_candidates=[])`; killed `drop_lineage_owner_repo_tokens`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless token inspection across candidate & pool items. |
| 2. Restore, rollback and migration rewind state | `holds` | Inherited lineage `owner_id`/`repo_id` remain blocked across rehydrated retry rechecks. |
| 3. Old binaries, old data, version fences | `holds` | Outbound item JSON schema unchanged. |
| 4. Every path to the same invariant | `fixed here` | Single `_item_internal_tokens` helper covers self and pool/sibling tokens on both branches & both gates. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Executed synchronously prior to payload digest/send verification. |
| 6. Authority, identity and scope | `holds` | Prevents cross-repo/inherited `owner_id`/`repo_id` disclosure even when `RESEND` or approved new recipient is active. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable` and 0 spawns. |
| 8. What actually left, and to whom | `fixed here` | Inherited `LineageRef.owner_id` & `repo_id` never appear in outbound keys, values, or `summary_kind`. |
| 9. The world outside the daemon | `not applicable` | Pure token filter + fake runner. |
| 10. Evidence and oracles | `fixed here` | Verified self/sibling/excluded-sibling lineage leaks on both branches + killed `drop_lineage_owner_repo_tokens`. |
| 11. The document agrees with itself | `fixed here` | Updated §2, §5, and §6. |

### Round-4 F3 (`Important` — Lens 6 & 8: Bind `meta.job_id == live.job_id` in `recheck_before_send`)
1. **Invariant:** A prepared review job may authorize send execution only under the exact `job_id` recorded in `internal_metadata` when its source window was pinned.
2. **Sibling sweep:** Added `live.job_id` / `meta.job_id` to the binding check at entry of `recheck_before_send` (returning `binding_mismatch`, `discarded=True`, `fallback=None`, `0` spawns), checked `_build_internal_metadata` (`live.job_id`), `prepare_review_job`, and `execute_prepared_review`. Added mismatched `live.job_id` test; killed `drop_recheck_job_id_binding`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pre-send binding check on prepared job metadata. |
| 2. Restore, rollback and migration rewind state | `holds` | Prevents replaying `job-1`'s pinned payload under a later `job-2` execution context. |
| 3. Old binaries, old data, version fences | `holds` | Pins 6-tuple job/scope identity `(job_id, owner_id, repo_id, checkout_id, task_id, session_ref)`. |
| 4. Every path to the same invariant | `fixed here` | Both `recheck_before_send` and `execute_prepared_review` enforce exact `job_id` binding. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Concurrent/subsequent jobs on the same task/session cannot reuse an earlier job's payload. |
| 6. Authority, identity and scope | `fixed here` | Enforces exact `meta.job_id == live.job_id` match before any gate or runner call. |
| 7. Fail closed at limits and on the unknown | `holds` | Fails closed with `binding_mismatch`, `discarded=True`, `fallback=None`, `0` spawns. |
| 8. What actually left, and to whom | `holds` | 0 outbound sends for mismatched job IDs. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Verified `binding_mismatch` with 0 spawns + killed `drop_recheck_job_id_binding`. |
| 11. The document agrees with itself | `fixed here` | Documented in §2, §4, and §6. |

### Round-4 M1 (`Minor` — Lens 10 & 11: Optional `source_window_digest` in `build_skill_review_fallback`)
1. **Invariant:** Direct pre-job `build_skill_review_fallback` calls must compute `source_window_digest` from exact readable binding refs when omitted, rather than relying on synthetic test digest placeholders.
2. **Sibling sweep:** Made `source_window_digest: str | None = None` optional in `build_skill_review_fallback` (computing `compute_review_window_digest` over readable refs when `None`, while `_fb` still passes pinned `meta.window_digest` / `win_digest`), updated all 4 direct fallback test calls in `test_sp4_review_input.py`, and asserted `fb.source_window_digest == compute_review_window_digest(..., source_refs=fb.material_refs)` (and readable refs digest even when `manual_submission_enabled=False`).
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure digest computation on fallback helper. |
| 2. Restore, rollback and migration rewind state | `holds` | Pre-job fallback digest accurately reflects live readable binding refs. |
| 3. Old binaries, old data, version fences | `holds` | Preserves explicit `source_window_digest` parameter for post-selection callers. |
| 4. Every path to the same invariant | `fixed here` | Pre-job direct fallback now computes the same window digest convention as `prepare_review_job`'s `fail_with_prelim`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Single `_readable_binding_refs` scan + post-refs `_manual_allowed_for` recheck preserved. |
| 6. Authority, identity and scope | `holds` | Keeps `material_refs=None` under `manual_submission_enabled=False` even while pinning readable pre-job window digest. |
| 7. Fail closed at limits and on the unknown | `holds` | Explicit `source_window_digest` strings still pass `kernel.require_sha256_digest`. |
| 8. What actually left, and to whom | `holds` | Direct test assertions verify exact window digest equality without placeholder bytes. |
| 9. The world outside the daemon | `not applicable` | Pure helper only. |
| 10. Evidence and oracles | `fixed here` | Observed Round-4 RED (`Missing named argument`) -> GREEN with digest equality assertions. |
| 11. The document agrees with itself | `fixed here` | Updated §1 and §2. |

### Round-4 M2 (`Minor` — Lens 10: Unshadowed `job_f1_leak` `internal_receipt_ids`)
1. **Invariant:** Sibling-token leakage recheck tests must match valid candidate `internal_receipt_ids` so failure proves sibling token exclusion rather than metadata mismatch.
2. **Sibling sweep:** Checked `job_f1_leak` and `job_inh_recheck` in `test_sp4_review_input.py`; preserved `leaking_cand.internal_receipt_ids` (non-empty `("served-rcpt-001",)` from `make_candidate`) on `job_f1_leak.internal_metadata`, added `exec_fc.fallback.reason == "source_unavailable"` & `runner.invocation_count == 0` assertions, and confirmed `drop_fallback_pool_from_recheck_tokens` is killed cleanly without `INVALID_INPUT` masking.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pre-send unit test fixture alignment. |
| 2. Restore, rollback and migration rewind state | `not applicable` | Test-only metadata alignment with no persistent mutation. |
| 3. Old binaries, old data, version fences | `holds` | Metadata matches `selected_items` 1:1. |
| 4. Every path to the same invariant | `holds` | Tested across both `recheck_before_send` and `execute_prepared_review`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Candidate passes all sequence/cutoff gates cleanly. |
| 6. Authority, identity and scope | `holds` | Metadata integrity passes so sibling token filter governs outcome. |
| 7. Fail closed at limits and on the unknown | `holds` | Asserts exact `"source_unavailable"` fallback & 0 spawns. |
| 8. What actually left, and to whom | `holds` | 0 leaked sibling tokens on `fallback_candidates=[]`. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Mutant `drop_fallback_pool_from_recheck_tokens` fails strictly on `gate_fc.allowed_to_send` assertion. |
| 11. The document agrees with itself | `holds` | Recorded in §5. |

### Round-4 M3 (`Minor` — Lens 10: Unshadowed Revocation Tests Across Zero-Eligible, `input_too_large`, & Post-Spawn `_fb`)
1. **Invariant:** Mid-evaluation fallback revocation tests must pass upstream O9/candidate gates cleanly and trigger revocation at the targeted `_readable_binding_refs` step.
2. **Sibling sweep:** Checked all F6 sub-cases in `test_sp4_review_input.py`: gave `ctx_unapp` matching `fp_unapp` + `host_receipt` (`make_host_receipt`) so case `(2)` reaches zero-eligible `not selected` instead of `profile_unverified`; parameterized `RevokingDuringRefsPolicyView(store, revoke_on_call=...)` so case `(3)` (`input_too_large`) revokes on ACL call #3 (inside `_fb`, after `_evaluate_candidate`); and added case `(5)` covering `execute_prepared_review` post-spawn failure fallback revocation.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Test-oracle precision across in-memory fallback steps. |
| 2. Restore, rollback and migration rewind state | `holds` | Simulates mid-flight policy revocation during ref reads. |
| 3. Old binaries, old data, version fences | `holds` | Uses valid O9 receipt matching secondary profile in case `(2)`. |
| 4. Every path to the same invariant | `fixed here` | Covers gate failure, zero-eligible, `input_too_large`, direct fallback, and post-spawn failure paths unshadowed. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Precise `revoke_on_call` thresholds prove each fallback path re-checks policy after refs. |
| 6. Authority, identity and scope | `holds` | Verifies `blocked_by_policy` and `material_refs is None` across all 5 cases. |
| 7. Fail closed at limits and on the unknown | `holds` | Case `(3)` reaches `MAX_REVIEW_OUTBOUND_BYTES` check before `_fb` revokes. |
| 8. What actually left, and to whom | `holds` | 0 `material_refs` emitted on any revoked path. |
| 9. The world outside the daemon | `not applicable` | Fake runner and proxy store only. |
| 10. Evidence and oracles | `fixed here` | All 5 F6 paths pass + `use_stale_manual_in_fail_with_prelim` killed. |
| 11. The document agrees with itself | `holds` | Recorded in §5. |

### Round-4 M4 (`Minor` — Lens 5 & 7: Safe Handling of Huge `int` `max_age_s` Without `OverflowError`)
1. **Invariant:** O9 receipt freshness checking must reject huge positive or negative integer `max_age_s` values as `UNKNOWN / receipt_expired` (`profile_unverified`) without raising `OverflowError`.
2. **Sibling sweep:** Replaced `math.isfinite(max_age_s)` on arbitrary `int` in `verify_review_profile_receipt` with guarded `limit_s = float(max_age_s)` catching `OverflowError`; checked `_check_live_execution_gates` (propagates `UNKNOWN` verdict into `"profile_unverified"` fallback cleanly). Added `10**400` and `-(10**400)` tests across direct receipt verify, `prepare_review_job`, and `execute_prepared_review`; killed `drop_ttl_overflow_guard`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure timestamp comparison without persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Fails closed cleanly without unhandled exception. |
| 3. Old binaries, old data, version fences | `holds` | Malformed large numeric TTL configs return `receipt_expired` verdict. |
| 4. Every path to the same invariant | `holds` | Prepare and retry share `verify_review_profile_receipt` via `_check_live_execution_gates`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | `try: float(max_age_s) except OverflowError` safely rejects `+/-10**400`. |
| 6. Authority, identity and scope | `holds` | Returns `profile_unverified` fallback cleanly respecting `manual_submission` rules. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Converts float-overflowing ints to `receipt_expired` / `profile_unverified` with 0 spawns. |
| 8. What actually left, and to whom | `holds` | 0 spawns on extreme TTL inputs. |
| 9. The world outside the daemon | `not applicable` | Pure arithmetic boundary. |
| 10. Evidence and oracles | `fixed here` | Tested `+/-10**400` across all 3 functions + killed `drop_ttl_overflow_guard`. |
| 11. The document agrees with itself | `fixed here` | Updated §1, §4, §5, and §6. |

### Round-4 M5 (`Minor` — Lens 6 & 11: Authoritative SQLite Provenance Rehydration Scope Boundary)
1. **Invariant:** SP4-2 pure-domain fixture validation relies on SP4-1/SP4-3 runtime callers rehydrating authoritative `CaptureEventRecord` revision binding, `ModelExchangeProof` DB origination, and server-recorded `LineageSet` completeness from live SQLite stores at both preparation and retry.
2. **Sibling sweep:** Added explicit trust-boundary docstrings on `prepare_review_job` and `recheck_before_send` in `src/superbrain/domain/improvement/review_input.py`, plus header/§2/§6 trust-boundary contract notes in `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` (parallel to `#25` M3 `host_receipt` store boundary).
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Documentation scope contract; DB rehydration belongs to SP4-1/SP4-3 runtime. |
| 2. Restore, rollback and migration rewind state | `holds` | Calls out live DB rehydration requirement at both prepare & retry across restarts/restores. |
| 3. Old binaries, old data, version fences | `holds` | Pins expected revision & `LineageSet` contract across SP3/SP4-1 boundary. |
| 4. Every path to the same invariant | `holds` | Documented consistently on both `prepare_review_job` and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Notes live DB provenance refresh before each send/retry attempt. |
| 6. Authority, identity and scope | `fixed here` | Clarifies trust boundary between pure domain verification and SQLite store rehydration. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing DB provenance fails closed once SP4-1 wires real stores. |
| 8. What actually left, and to whom | `holds` | Explicitly preserves `fixture` boundary (`FIXTURE_SCOPE_LABEL = "fixture"`). |
| 9. The world outside the daemon | `holds` | SQLite store origin belongs to SP3/SP4-1 runtime outside SP4-2 pure-domain fixtures. |
| 10. Evidence and oracles | `holds` | Tests explicitly document and pin `fixture` scope. |
| 11. The document agrees with itself | `fixed here` | Docstrings in `review_input.py` and doc header/§2/§6/§10 align 1:1. |


---

## 11. Stage-2 Round-5 Codex Finding Remediation Notes (3-Part Fix Notes for `#52`)

### Round-5 F1 (`Important` — Lens 5 & 8: Post-Scan Confirmation of All Selected Items' ACLs, Quarantine, Egress, & Approval)
1. **Invariant:** Every selected item and its exact recipient approval/policy must remain authorized through final send admission (both `prepare_review_job` and `recheck_before_send`) after candidate validation completes.
2. **Sibling sweep:** Extracted `_authorize_item_policy(item, live, branch)` shared by `_evaluate_candidate` and `_post_scan_confirm(selected, live)`; `_post_scan_confirm` runs after the candidate loop in `prepare_review_job` (routing through `fail_with_prelim`) and after payload/metadata tamper verification in `recheck_before_send` (routing through `fail` so `INVALID_INPUT` still beats revocation), re-checking `_source_access_error` (quarantine, tombstone, expiry, read ACL), `_lineage_policies_valid`, and `_check_new_recipient_lineage`, plus final live `_manual_allowed_for` & `post_session_review_enabled`. Checked `input_too_large` & post-spawn `_fb` paths (do not admit sends and re-run `_readable_binding_refs` + `_manual_allowed_for`). Added 6 cross-item mid-scan revocation tests (`acl`, `quarantine`, `tombstone`, `expire` on `RESEND`; `egress_off`, `revoke_approval` on `APPROVED_NEW_RECIPIENT`) across prepare and retry + positive twin; killed `drop_post_scan_item_auth`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory preparation/recheck gates with no durable writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Mid-scan revocation/downgrade immediately prevents job admission and runner spawn. |
| 3. Old binaries, old data, version fences | `holds` | Uses existing `ExclusionReason` and `source_unavailable` / `blocked_by_policy` fallback reasons cleanly. |
| 4. Every path to the same invariant | `fixed here` | Shared `_authorize_item_policy` + `_post_scan_confirm` protect both `prepare_review_job` and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Bounded `O(N)` post-scan confirmation closes cross-item `has_read_acl` revocation TOCTOU window (`#52` F1). |
| 6. Authority, identity and scope | `holds` | Confirms per-item ACLs, `(owner_id, repo_id)` lineage policies, and `NewRecipientApproval` binding across all selected items. |
| 7. Fail closed at limits and on the unknown | `holds` | Returns `job=None` / `allowed_to_send=False` (`source_unavailable`) with `0` spawns on any post-scan revocation. |
| 8. What actually left, and to whom | `fixed here` | 0 bytes leave for any source whose ACL/quarantine/tombstone/expiry/egress/approval was revoked mid-scan. |
| 9. The world outside the daemon | `not applicable` | Fixture `FakePolicyStore` / proxy store and `FakeSendPointRunner` only. |
| 10. Evidence and oracles | `fixed here` | Observed Round-5 RED (`AssertionError: acl`) -> GREEN across all 6 variants + killed `drop_post_scan_item_auth`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §2, §4, §5, and §6. |

### Round-5 F2 (`Important` — Lens 5, 6 & 8: Immutable Pre-ACL Content Snapshot & Alias Detachment)
1. **Invariant:** Digest verification, internal-token scanning, and outbound canonical JSON serialization must operate on the exact same immutable snapshot so mid-call mutation of `item.content` cannot smuggle unverified bytes outbound.
2. **Sibling sweep:** Added `clone_json` and `decode_verified_json` in `_review_models.py`; `ReviewCandidateItem.__post_init__` and `OutboundReviewItem.__post_init__` detach caller-supplied JSON trees via `clone_json`; `_evaluate_candidate` takes a single pre-ACL `snap_obj = clone_json(item.content)` & immutable `snap_bytes = canonical.canonical_json(snap_obj)` BEFORE any `policy_view` call, feeds `snap_obj` into `_content_carries_internal_ref` and `snap_bytes` into digest verification & `SelectedReviewItem.verified_content_json`; `_build_outbound_payload` decodes `decode_verified_json(s.verified_content_json)` instead of rereading `s.candidate.content`; `_post_scan_confirm` additionally verifies `canonical_json(sel.candidate.content) == sel.verified_content_json` after policy scans. Checked `_readable_binding_refs` (re-digests `item.content` directly before ACL check and only emits `ObjectRef`). Added caller-aliasing tests and top-level/nested `list` mid-ACL mutation tests (both candidate-only and lockstep outbound-mirror) across prepare and retry; killed `reread_mutable_content_in_outbound`, `drop_content_mutation_confirm`, `drop_candidate_content_clone`, and `drop_outbound_content_clone`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory JSON isolation without disk persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Retry recheck snapshots and verifies fresh canonical bytes independently before `policy_view`. |
| 3. Old binaries, old data, version fences | `holds` | `SelectedReviewItem(cand, branch)` 2-arg default stays backwards compatible while `decode_verified_json` enforces non-empty snapshot on outbound build. |
| 4. Every path to the same invariant | `fixed here` | Both candidate & outbound models detach aliases, and both `prepare_review_job` & `recheck_before_send` build from `verified_content_json`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Pre-ACL `snap_bytes` snapshot eliminates concurrent/callback mutation TOCTOU between digest, scan, and serialization. |
| 6. Authority, identity and scope | `fixed here` | Unverified in-memory content changes cannot bypass digest verification or smuggle unapproved bytes into `ReviewOutboundPayload`. |
| 7. Fail closed at limits and on the unknown | `holds` | Empty `verified_content_json` raises `INVALID_INPUT`; mid-ACL `item.content` drift fails with `source_unavailable` or `INVALID_INPUT`. |
| 8. What actually left, and to whom | `fixed here` | Outbound payload contains strictly exact verified snapshot bytes; 0 mutated bytes leave in any path. |
| 9. The world outside the daemon | `not applicable` | Fixture fake runner only. |
| 10. Evidence and oracles | `fixed here` | Verified top-level & nested list mutations on both prepare & retry + killed all 4 F2 mutants. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §4, §5, and §6. |

### Round-5 F3 (`Important` — Lens 4 & 8: Ban `host_receipt.build_digest` & `session_record.active_segment_id` in `_live_internal_tokens`)
1. **Invariant:** Every known internal provenance identifier present on `ReviewLiveContext` (including `session_record.active_segment_id`, `host_receipt.build_digest`, and `principal.owner_id`) must be excluded from outbound `summary_kind` and nested `content` keys/values on both branches.
2. **Sibling sweep:** Checked all fields of `ReviewLiveContext`, `Principal`, `SessionRecord`, `ReviewHostReceipt`, and `ReviewProfileFingerprint`; added `live.session_record.active_segment_id or ""`, `live.host_receipt.build_digest`, and `live.principal.owner_id` to `_live_internal_tokens` (used identically by `_evaluate_candidate` in both `prepare_review_job` and `recheck_before_send` across `RESEND` & `APPROVED_NEW_RECIPIENT`). Added key/value leak tests for both tokens on both branches and retry; killed `drop_build_digest_token` and `drop_active_segment_id_token`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless token collection over `ReviewLiveContext`. |
| 2. Restore, rollback and migration rewind state | `holds` | Live `session_record.active_segment_id` and `host_receipt.build_digest` are re-scanned at retry. |
| 3. Old binaries, old data, version fences | `holds` | Existing outbound schema unchanged; only internal token denylist expands. |
| 4. Every path to the same invariant | `fixed here` | Single `_live_internal_tokens` helper serves prepare and recheck on both branches. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Token scan runs synchronously on pre-ACL snapshot `snap_obj`. |
| 6. Authority, identity and scope | `holds` | Prevents internal build digests & unpooled session segment IDs from crossing egress boundaries. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes offending candidates with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable` (`0` spawns). |
| 8. What actually left, and to whom | `fixed here` | Neither `build_digest` nor unpooled `active_segment_id` can appear in outbound keys, values, or `summary_kind`. |
| 9. The world outside the daemon | `not applicable` | Pure domain filter + fake runner. |
| 10. Evidence and oracles | `fixed here` | Tested both tokens on both branches + retry, and killed `drop_build_digest_token` & `drop_active_segment_id_token`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §5, and §6. |

### Round-5 M1 (`Minor` — Lens 6 & 7: Strict `ExposureEvidence` Typing in `ReviewCandidateItem` & `_evaluate_candidate`)
1. **Invariant:** `declared_exposure` must accept only `ExposureEvidence` enum members or `None`, failing closed on malformed string spellings at both model construction and candidate evaluation.
2. **Sibling sweep:** Checked all optional/enum fields on `NewRecipientApproval`, `ReviewCandidateItem`, and `ReviewLiveContext` in `_review_models.py`; added runtime validation in `ReviewCandidateItem.__post_init__` for `declared_exposure` (`ExposureEvidence | None`), `source_segment` (`SessionSegmentRecord | None`), `model_exchange` (`ModelExchangeProof | None`), `holder_kind` (non-empty `str`), `holder_id` (`str | None`), and `internal_receipt_ids` (`tuple` of non-empty `str`); hardened `_evaluate_candidate` line 301 to reject `exp not in (None, continuity.ExposureEvidence.SENT_TO_RECIPIENT)` as `UNKNOWN_EXPOSURE`. Killed `drop_declared_exposure_validation` and `drop_runtime_exposure_fallback`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory value-object and candidate validation only. |
| 2. Restore, rollback and migration rewind state | `holds` | Reloaded/reconstructed candidates reject plain-string exposure values cleanly. |
| 3. Old binaries, old data, version fences | `holds` | Valid `ExposureEvidence` enum values and `None` remain accepted. |
| 4. Every path to the same invariant | `fixed here` | Enforced both in `ReviewCandidateItem.__post_init__` and fail-closed in `_evaluate_candidate`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Type check completes O(1) prior to policy calls. |
| 6. Authority, identity and scope | `fixed here` | Rejects untrusted `"local_only"` / `"unknown"` / arbitrary string bypasses cleanly. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Raises `BrainError(INVALID_INPUT)` at construction and returns `UNKNOWN_EXPOSURE` even on bypassed instances. |
| 8. What actually left, and to whom | `holds` | 0 items with unvalidated exposure can leave outbound. |
| 9. The world outside the daemon | `not applicable` | Pure domain model & evaluator check. |
| 10. Evidence and oracles | `fixed here` | Tested `"local_only"`/`"unknown"`/`"sent_to_recipient"` strings + `object.__setattr__` bypass; killed both M1 mutants. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §5, and §6. |

### Round-5 M2 (`Minor` — Lens 10: Align `tampered_job_f3` Metadata Against Masking)
1. **Invariant:** Re-check token-exclusion tests must keep `internal_metadata` (`branch`, `lineage`, `internal_receipt_ids`, `source_refs`, `window_digest`) consistent with the substituted candidate so failure proves token exclusion rather than `INVALID_INPUT`.
2. **Sibling sweep:** Swept all `replace(...job...)` constructs across `tests/integration/test_sp4_review_input.py` (`tampered_job_f3`, `job_f1_leak`, `job_inh_recheck`, `relabel_cand`, plus new `job_t5`, `job_ov`); aligned `tampered_job_f3` with `branch=ReviewSendBranch.RESEND`, `lineage=bad_sib_cand.lineage`, and `internal_receipt_ids=bad_sib_cand.internal_receipt_ids`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pre-send unit test fixture alignment. |
| 2. Restore, rollback and migration rewind state | `not applicable` | Test-only metadata alignment with no persistent mutation. |
| 3. Old binaries, old data, version fences | `holds` | Metadata matches substituted candidate 1:1. |
| 4. Every path to the same invariant | `holds` | Swept every job-tampering fixture block in `test_sp4_review_input.py`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Passes upstream sequence/cutoff gates (`last_verified_model_call_seq=50`). |
| 6. Authority, identity and scope | `holds` | Metadata equality holds so sibling token check governs `"source_unavailable"`. |
| 7. Fail closed at limits and on the unknown | `holds` | Asserts `blocked_reason == "source_unavailable"`. |
| 8. What actually left, and to whom | `holds` | 0 leaked sibling tokens at recheck. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | `drop_live_and_sibling_tokens` fails cleanly on token exclusion instead of masked `INVALID_INPUT`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §5 and §6. |

### Round-5 M3 (`Minor` — Lens 5 & 10: Unshadowed `excl-after-last-call` & Independent Sequence/Timestamp Overrun Tests)
1. **Invariant:** Post-model-call cutoff checks (`sequence > last_verified_model_call_seq` and `recorded_at > last_verified_model_call_at`) must each independently exclude otherwise valid `model_io` items at both preparation and send recheck.
2. **Sibling sweep:** Updated `excl-after-last-call` in `tests/support/sp4_review_input_fixtures.py` to carry valid `channel_kind="model_io"`, `attach_exchange=True`, and `declared_exposure=ExposureEvidence.SENT_TO_RECIPIENT`; added `after-seq-only` (`sequence=11 > 10`, `recorded_at <= cutoff`), `after-time-only` (`sequence=10`, `recorded_at=09:40:01Z > 09:40:00Z`), and exact-boundary positive twin (`sequence=10`, `recorded_at=09:40:00Z`) across both `prepare_review_job` and `recheck_before_send` / `execute_prepared_review` (`0` spawns); killed `drop_model_call_seq_cutoff` and `drop_model_call_time_cutoff`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure event-sequence and timestamp cutoff tests. |
| 2. Restore, rollback and migration rewind state | `holds` | Re-evaluated identically at `recheck_before_send` on retries. |
| 3. Old binaries, old data, version fences | `holds` | Existing `after_last_verified_model_call` reason preserved. |
| 4. Every path to the same invariant | `fixed here` | Both sequence and timestamp cutoffs verified across both `prepare_review_job` and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Proves independent rejection on sequence overrun alone, timestamp overrun alone, and exact boundary pass. |
| 6. Authority, identity and scope | `holds` | Valid `model_io` proofs ensure cutoff checks are not shadowed by `LOCAL_ONLY_EXPOSURE` or `UNKNOWN_EXPOSURE`. |
| 7. Fail closed at limits and on the unknown | `holds` | Boundary `(10, 09:40:00Z)` admitted; `(11, 09:15:00Z)` and `(10, 09:40:01Z)` rejected (`0` spawns). |
| 8. What actually left, and to whom | `holds` | Only boundary item permitted outbound (`0` overrun items sent). |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Independently kills both `drop_model_call_seq_cutoff` and `drop_model_call_time_cutoff`. |
| 11. The document agrees with itself | `fixed here` | Updated §3, §5, and §6. |


---

## 12. Stage-2 Round-6 Codex Finding Remediation Notes (3-Part Fix Notes for `#72`)

### Round-6 F1 (`Important` — Lens 6 & 8: Require `source_ref.kind == "event"` Across All `event_refs`, `source_refs`, & `material_refs` Paths)
1. **Invariant:** Every candidate admitted into `event_refs` (`ReviewJobInternalMetadata.source_refs`, `compute_review_window_digest`) or manual `SkillReviewFallback.material_refs` must reference an `"event"` `ObjectRef` (`source_ref.kind == "event"`), never arbitrary non-event kinds.
2. **Sibling sweep:** Added `require_event_refs` in `_review_models.py`, invoked inside `ReviewJobInternalMetadata.__post_init__`, `SkillReviewFallback.__post_init__` (when `material_refs is not None`), and `compute_review_window_digest`; added `item.source_ref.kind != "event"` exclusion (`DISALLOWED_CONTENT_KIND`) in `_evaluate_candidate` and `item.source_ref.kind == "event"` filtering in `_readable_binding_refs`; checked `recheck_before_send` (rejects non-event candidates with `source_unavailable` and triggers `exp_meta` / `INVALID_INPUT` if `internal_metadata.source_refs` is forged) and `fail_with_prelim` / `build_skill_review_fallback`. Added mixed-pool, zero-eligible fallback, direct `build_skill_review_fallback`, direct `compute_review_window_digest`/`ReviewJobInternalMetadata`/`SkillReviewFallback` sink rejection, and `recheck_before_send` tests for both `FILTERED_TURN` (`kind="lesson"`) and `OBSERVED_HANDOFF_ITEM` (`kind="skill"`); killed `drop_event_kind_in_eval`, `drop_event_kind_in_readable_refs`, `drop_event_kind_in_window_digest`, and `drop_event_kind_in_models`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory validation and immutable value-object checks without persistent state. |
| 2. Restore, rollback and migration rewind state | `holds` | `recheck_before_send` and `ReviewJobInternalMetadata.__post_init__` enforce `kind == "event"` on rehydrated/retried jobs. |
| 3. Old binaries, old data, version fences | `holds` | Preserves `"event_refs"` schema in `compute_review_window_digest` while forbidding non-event kinds from entering it. |
| 4. Every path to the same invariant | `fixed here` | Enforced across `_evaluate_candidate`, `_readable_binding_refs`, `compute_review_window_digest`, `ReviewJobInternalMetadata`, `SkillReviewFallback`, and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Synchronous O(N) ref validation with no extra `policy_view` calls. |
| 6. Authority, identity and scope | `fixed here` | Ensures `lesson`/`skill`/arbitrary `ObjectRef`s cannot masquerade as session events in `source_refs` or `material_refs`. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes non-`"event"` candidates per-item (`DISALLOWED_CONTENT_KIND`) and raises `INVALID_INPUT` on invalid ref sinks. |
| 8. What actually left, and to whom | `fixed here` | Neither outbound jobs nor `SkillReviewFallback.material_refs` ever receive non-`"event"` refs. |
| 9. The world outside the daemon | `not applicable` | Fixture fake store and runner only. |
| 10. Evidence and oracles | `fixed here` | Observed Round-6 RED (`1 failed`) -> GREEN across both `FILTERED_TURN` & `OBSERVED_HANDOFF_ITEM` + killed all 4 `event_kind` mutants. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §5, and §6. |

### Round-6 F2 (`Important` — Lens 4 & 8: Ban `profile_config_digest`, `RecipientProfile` Digests, & `item_id` in `_live_internal_tokens`)
1. **Invariant:** All internal SHA-256 provenance/fingerprint identifiers on `ReviewLiveContext`, verified receipts/fingerprints, and candidate pools (including `profile_config_digest`, non-`"unknown"` `RecipientProfile` digests, and candidate `item_id`s) must be excluded from outbound `summary_kind` and nested `content` keys/values on both send branches.
2. **Sibling sweep:** Added `profile_digests` (`provider_endpoint_digest`, `model_config_digest`, `account_digest` when `!= "unknown"`) and `fingerprint_tokens` (`profile_config_digest` + `profile_digests`) in `_review_models.py`; added `item.item_id`, `seg.profile`, and `mx.recipient_profile` digests in `_item_internal_tokens`, and `live.current_fingerprint`, `live.target_profile`, and `hr.fingerprint` tokens in `_live_internal_tokens` (shared by `prepare_review_job` and `recheck_before_send` across `RESEND` and `APPROVED_NEW_RECIPIENT`, keeping `#32` short-ID substring note documented in §2). Added key/value leak tests across both branches and `recheck_before_send(..., fallback_candidates=[])`; killed `drop_item_id_token`, `drop_profile_digests_token`, and `drop_config_digest_token`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless token collection and scanning only. |
| 2. Restore, rollback and migration rewind state | `holds` | Retry gate rebuilds full live fingerprint, recipient, and pool tokens on every attempt. |
| 3. Old binaries, old data, version fences | `holds` | Outbound item JSON shape unchanged; `"unknown"` partial digests are skipped so false positives never trigger on partial records. |
| 4. Every path to the same invariant | `fixed here` | Single `_item_internal_tokens` + `_live_internal_tokens` path serves prepare and recheck on both branches. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Token scan runs on immutable pre-ACL `snap_obj`. |
| 6. Authority, identity and scope | `holds` | Prevents leaking endpoint, model, account, config digests, or candidate IDs across egress boundaries. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable` (`0` spawns). |
| 8. What actually left, and to whom | `fixed here` | Zero `profile_config_digest`, `RecipientProfile` digests, or sibling `item_id`s can appear outbound. |
| 9. The world outside the daemon | `not applicable` | Pure domain filter + fake runner. |
| 10. Evidence and oracles | `fixed here` | Verified leaks on both branches + recheck `fallback_candidates=[]`; killed all 3 F2 mutants. |
| 11. The document agrees with itself | `fixed here` | Updated §2, §5, and §6. |

### Round-6 M1 (`Minor` — Lens 7 & 10: Identity Checks on `StrEnum` Fields (`declared_exposure` & `SessionRecord.state`))
1. **Invariant:** Enum-typed domain controls (`declared_exposure` and `SessionRecord.state`) must check exact enum member identity (`is`), never string-equivalent `in`/`==` comparisons that admit bypassed plain `str` values (`"sent_to_recipient"`, `"ended"`).
2. **Sibling sweep:** Audited every enum check in `review_input.py` (`ReviewReceiptKind.NATIVE`, `ReviewSourceKind`, `ExposureEvidence`, `SessionState`, `ReviewSendBranch`): replaced `exp not in (None, SENT_TO_RECIPIENT)` with `exp is not None and exp is not SENT_TO_RECIPIENT` in `_evaluate_candidate`, and replaced `sr.state in (ENDED, IN_PROGRESS_UNKNOWN)` with `is` checks in `_check_live_execution_gates` (`ReviewReceiptKind` & `ReviewSourceKind` already used `is`). Added `"local_only"`, `"sent_to_recipient"`, and `"unknown"` bypassed `declared_exposure` tests at both prepare and `recheck_before_send`, plus plain-string `"ended"` `SessionRecord.state` bypass test; killed `use_strenum_eq_instead_of_is` and `use_strenum_in_for_session_state`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory enum identity checks without persistent writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Rehydrated or deserialized plain-string bypasses fail closed on prepare and retry. |
| 3. Old binaries, old data, version fences | `holds` | Canonical `ExposureEvidence` and `SessionState` enum members behave identically. |
| 4. Every path to the same invariant | `fixed here` | All enum checks across `_evaluate_candidate` and `_check_live_execution_gates` use strict `is` identity. |
| 5. Concurrency, shutdown and cutoffs | `holds` | O(1) identity check before external policy calls. |
| 6. Authority, identity and scope | `holds` | Prevents plain string spoofing of `SENT_TO_RECIPIENT` or `ENDED` state. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Plain `"sent_to_recipient"` yields `UNKNOWN_EXPOSURE` / `source_unavailable`; `"ended"` yields `session_still_active` (`0` spawns). |
| 8. What actually left, and to whom | `holds` | `0` items with non-enum exposure or state flags leave outbound. |
| 9. The world outside the daemon | `not applicable` | Pure Python enum boundary check. |
| 10. Evidence and oracles | `fixed here` | Killed both `use_strenum_eq_instead_of_is` and `use_strenum_in_for_session_state` cleanly. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §5, and §6. |

### Round-6 M2 (`Minor` — Lens 10: Direct `ReviewCandidateItem` Alias Detachment Test Without `make_candidate` `deepcopy`)
1. **Invariant:** Alias-detachment tests targeting `ReviewCandidateItem.__post_init__` must pass caller-owned mutable JSON directly to `ReviewCandidateItem` without an intervening fixture `deepcopy` masking mutations.
2. **Sibling sweep:** Checked `tests/support/sp4_review_input_fixtures.py:350` (`make_candidate`) and `tests/integration/test_sp4_review_input.py:2166-2188`; added a direct `ReviewCandidateItem(...)` construction test (`direct-alias-m2`) passing raw mutable `direct_dict` (with nested `steps` list), mutating `direct_dict` top-level & nested keys after construction, asserting `direct_cand.content` equality, and verifying clean send (`drop_candidate_content_clone` fails `2 failed, 12 passed`).
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Test-oracle precision for in-memory object construction. |
| 2. Restore, rollback and migration rewind state | `not applicable` | No persistent state touched. |
| 3. Old binaries, old data, version fences | `holds` | Exercises `ReviewCandidateItem.__post_init__` `clone_json` path directly. |
| 4. Every path to the same invariant | `holds` | Both `ReviewCandidateItem` and `OutboundReviewItem` have unmasked direct alias detachment tests. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Eliminates `deepcopy` test masking so caller-mutation race stays unshadowed. |
| 6. Authority, identity and scope | `holds` | Verifies post-construction caller dict tampering cannot corrupt pinned content digest. |
| 7. Fail closed at limits and on the unknown | `holds` | `ReviewCandidateItem.__post_init__` still runs `canonical.validate_json` before `clone_json`. |
| 8. What actually left, and to whom | `holds` | Outbound payload contains only pre-mutation JSON bytes. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Unmasked direct `ReviewCandidateItem` test kills `drop_candidate_content_clone` directly. |
| 11. The document agrees with itself | `fixed here` | Recorded in §5 and §6. |

### Round-6 M3 (`Minor` — Lens 11: Align `excl-after-last-call` Matrix Row With `last_verified_model_call_seq=12`)
1. **Invariant:** Documented test parameters in exclusion matrices must match the exact fixture constants in code without conflating distinct datasets.
2. **Sibling sweep:** Checked `tests/support/sp4_review_input_fixtures.py:635` (`build_exclusion_matrix_dataset` passes `last_verified_model_call_seq=12`) and `make_live_context` (`last_verified_model_call_seq=10` used by isolated Round-5 `after-seq-only` / `after-time-only` tests); updated §3 line 67 of `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md` to `sequence=13 > 12`.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Documentation consistency alignment only. |
| 2. Restore, rollback and migration rewind state | `not applicable` | No state transition code altered. |
| 3. Old binaries, old data, version fences | `not applicable` | Documentation edit only. |
| 4. Every path to the same invariant | `holds` | Both `13 > 12` (matrix dataset) and `11 > 10` (isolated cutoff test) are accurately distinguished. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Matches `last_verified_model_call_seq=12` in `build_exclusion_matrix_dataset`. |
| 6. Authority, identity and scope | `not applicable` | Documentation alignment only. |
| 7. Fail closed at limits and on the unknown | `not applicable` | Documentation alignment only. |
| 8. What actually left, and to whom | `not applicable` | Documentation alignment only. |
| 9. The world outside the daemon | `not applicable` | Documentation alignment only. |
| 10. Evidence and oracles | `holds` | Code values in `sp4_review_input_fixtures.py:635` & `test_sp4_review_input.py:2371` match §3 verbatim. |
| 11. The document agrees with itself | `fixed here` | Aligned §3 row (`13 > 12`) with fixture & §12. |

### Round-6 M4 (`Minor` — Lens 5 & 11: Consistent SQLite Snapshot Contract for `ReviewPolicyStoreView` & Late Own-Repo Egress Recheck)
1. **Invariant:** Pure-domain policy verification over `ReviewPolicyStoreView` relies on SP4-1/SP4-3 runtime callers backing `ReviewPolicyStoreView` with one consistent SQLite read snapshot/transaction across preparation, pre-send recheck, and fallback emission.
2. **Sibling sweep:** Added explicit snapshot-transaction boundary docstrings on `ReviewPolicyStoreView` (`_review_models.py`), `build_skill_review_fallback`, `prepare_review_job`, and `recheck_before_send` (`review_input.py`), plus header Trust Boundaries, §2, and §6 of `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md`; also hardened `_post_scan_confirm` to re-check `policy.provider_egress_enabled` when any `APPROVED_NEW_RECIPIENT` item is present, verified via `LateEgressOffView` (`p_late_m4`, killing `drop_post_scan_own_egress_recheck`).
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure-domain contract documentation and read-only policy check. |
| 2. Restore, rollback and migration rewind state | `holds` | Snapshot contract + SQLite provenance rehydration cover restarts/restores consistently. |
| 3. Old binaries, old data, version fences | `holds` | Leaves 6-method `ReviewPolicyStoreView` Protocol untouched cleanly on baseline `33f017f`. |
| 4. Every path to the same invariant | `fixed here` | Documented consistently across `ReviewPolicyStoreView`, `build_skill_review_fallback`, `prepare_review_job`, `recheck_before_send`, and doc §0/§2/§6. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Explicitly scopes sequential multi-item fixture reads vs SP4-1 SQLite snapshot isolation and closes late own-repo egress disablement in `_post_scan_confirm`. |
| 6. Authority, identity and scope | `holds` | Ensures `APPROVED_NEW_RECIPIENT` requires live `provider_egress_enabled=True` through final confirmation. |
| 7. Fail closed at limits and on the unknown | `holds` | Missing/disabled `provider_egress_enabled` fails closed with `"source_unavailable"` (`0` spawns). |
| 8. What actually left, and to whom | `holds` | `0` egress-disabled `APPROVED_NEW_RECIPIENT` payloads leave. |
| 9. The world outside the daemon | `holds` | Clearly places SQLite transaction isolation responsibility at the SP4-1/SP4-3 runtime adapter boundary. |
| 10. Evidence and oracles | `fixed here` | Added `LateEgressOffView` test + killed `drop_post_scan_own_egress_recheck`. |
| 11. The document agrees with itself | `fixed here` | Code docstrings and doc §0/§2/§5/§6/§12 match 1:1. |


---

## 13. Stage-2 Round-7 Codex Finding Remediation Notes (3-Part Fix Notes for `#77`)

### Round-7 F1 (`Important` — Lens 5 & 8: Fresh Per-Invocation SQLite Read Snapshot Contract)
1. **Invariant:** Each invocation of `prepare_review_job`, `recheck_before_send`/retry, and post-run `build_skill_review_fallback` must read current authority inside its own fresh, internally consistent snapshot/transaction rather than reusing a snapshot across attempts.
2. **Sibling sweep:** Audited and reworded docstrings on `ReviewPolicyStoreView` (`_review_models.py`), `build_skill_review_fallback`, `prepare_review_job`, `recheck_before_send`, and `execute_prepared_review` (`review_input.py`) plus header Trust Boundaries, §2, §6, and §13 of `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md`, explicitly prohibiting reusing a preparation snapshot during `recheck_before_send` or post-`runner.run` fallback.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Documentation/interface contract; SQLite transactions live in SP4-1 runtime. |
| 2. Restore, rollback and migration rewind state | `holds` | Fresh snapshot per invocation ensures retries and post-run fallback observe post-restore revocations. |
| 3. Old binaries, old data, version fences | `holds` | Preserves 6-method `ReviewPolicyStoreView` Protocol cleanly on baseline `33f017f`. |
| 4. Every path to the same invariant | `fixed here` | Updated `ReviewPolicyStoreView`, `prepare_review_job`, `recheck_before_send`, `execute_prepared_review`, `build_skill_review_fallback`, and doc §0/§2/§6. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Eliminates misleading cross-attempt snapshot reuse wording; requires fresh transaction per attempt and post-run fallback. |
| 6. Authority, identity and scope | `fixed here` | Keeps SP4-2 fixture boundaries explicit vs SP4-1 runtime SQLite isolation. |
| 7. Fail closed at limits and on the unknown | `holds` | Combined with `_post_scan_confirm`, stale/revoked authority cannot carry over from preparation to send. |
| 8. What actually left, and to whom | `fixed here` | Prevents stale-prepare-snapshot leakage across retries or post-run manual fallback emission. |
| 9. The world outside the daemon | `holds` | Calls out live policy changes occurring externally while `runner.run` executes (`execute_prepared_review`). |
| 10. Evidence and oracles | `holds` | Verified across `FakePolicyStore` live-mutation tests between prepare, retry, and post-spawn fallback. |
| 11. The document agrees with itself | `fixed here` | Docstrings and doc header/§2/§6/§13 match 1:1. |

### Round-7 F2 (`Important` — Lens 4 & 8: Include `item.content_digest` & `mx.item_digest` in `_item_internal_tokens`)
1. **Invariant:** Every internal SHA-256 provenance/exchange digest across all candidates in the pool (including excluded siblings) must be excluded from outbound `summary_kind` and nested `content` keys/values on both `prepare_review_job` and `recheck_before_send`.
2. **Sibling sweep:** Added `item.content_digest` and `mx.item_digest` (when `model_exchange` is present) to `_item_internal_tokens(item)` (`review_input.py`), consumed by both `prepare_review_job` (`ordered`) and `recheck_before_send` (`token_pool` retaining `job.fallback_pool` + `selected_items` even when `fallback_candidates=[]`). Verified `source_ref.digest` and `LineageRef` digests remain covered. Added excluded `DIGEST_MISMATCH` sibling tests with distinct `content_digest` & `mx.item_digest` across `RESEND`, `APPROVED_NEW_RECIPIENT`, and `recheck_before_send(..., fallback_candidates=[])`; killed `drop_item_content_digest_token` and `drop_mx_item_digest_token`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless token collection across candidate pools. |
| 2. Restore, rollback and migration rewind state | `holds` | Excluded sibling digests remain banned via `job.fallback_pool` across retries. |
| 3. Old binaries, old data, version fences | `holds` | Outbound item JSON schema unchanged. |
| 4. Every path to the same invariant | `fixed here` | Single `_item_internal_tokens` helper protects prepare and recheck on both branches. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Token scan runs synchronously on immutable `snap_obj`. |
| 6. Authority, identity and scope | `holds` | Prevents excluded/tampered candidate or exchange digests from leaking outbound. |
| 7. Fail closed at limits and on the unknown | `holds` | Excludes with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable` (`0` spawns). |
| 8. What actually left, and to whom | `fixed here` | Distinct `item.content_digest` and `mx.item_digest` cannot appear outbound even from excluded `fallback_pool` items. |
| 9. The world outside the daemon | `not applicable` | Pure token filter + fake runner. |
| 10. Evidence and oracles | `fixed here` | Observed Round-7 RED (`1 failed`) -> GREEN across both branches & `fallback_candidates=[]`; killed both F2 mutants. |
| 11. The document agrees with itself | `fixed here` | Recorded in §2, §5, and §6. |

### Round-7 F3 (`Important` — Lens 6 & 8: Preserve & Verify Per-Item `(source_ref, lineage)` Association in `ReviewJobInternalMetadata`)
1. **Invariant:** `ReviewJobInternalMetadata` must preserve and verify the association between each selected outbound item (`source_ref`) and its own `LineageSet` (as required by §8.10:881), rather than only an aggregate set union across all items.
2. **Sibling sweep:** Added `item_lineages: tuple[tuple[kernel.ObjectRef, kernel.LineageSet], ...] = ()` on `ReviewJobInternalMetadata` (validated in `__post_init__` as `(event ObjectRef, frozenset[LineageRef])` pairs), populated by `_build_internal_metadata`, and checked 1:1 against `exp_meta.item_lineages` (derived from `rechecked`) inside `recheck_before_send`. Updated the 6 single-item job-tamper/recheck helper constructs in `test_sp4_review_input.py` (`tampered_job_f3`, `job_f1_leak`, `job_inh_recheck`, `job_t5`, `job_ov`, `job_r6`) and new `job_n`/`job_d` to pass aligned `item_lineages`. Added tests swapping `LineageRef` between two selected items (`RESEND` and mixed `RESEND` + `APPROVED_NEW_RECIPIENT`) and omitting `item_lineages=()`; killed `drop_item_lineages_equality_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory job metadata binding check. |
| 2. Restore, rollback and migration rewind state | `holds` | Retried jobs verify exact per-item lineage attribution on every attempt. |
| 3. Old binaries, old data, version fences | `holds` | Rejects missing/empty `item_lineages=()` on non-empty jobs (`INVALID_INPUT`). |
| 4. Every path to the same invariant | `fixed here` | `_build_internal_metadata` and `recheck_before_send` verify both `lineage` union and `item_lineages` pairs. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Synchronous tuple equality check before post-scan confirmation. |
| 6. Authority, identity and scope | `fixed here` | Pins exact `LineageSet` to each `(source_ref)` across `RESEND` and mixed `APPROVED_NEW_RECIPIENT` jobs. |
| 7. Fail closed at limits and on the unknown | `holds` | Raises `BrainError(INVALID_INPUT)` on swapped, tampered, or omitted `item_lineages` (`0` spawns). |
| 8. What actually left, and to whom | `fixed here` | Outbound payload still strips all lineage; internal job metadata accurately attributes each item's sources. |
| 9. The world outside the daemon | `not applicable` | Fixture metadata + fake runner only. |
| 10. Evidence and oracles | `fixed here` | Verified same-union `LineageRef` swap fails `INVALID_INPUT` + killed `drop_item_lineages_equality_check`. |
| 11. The document agrees with itself | `fixed here` | Updated §2, §5, and §6. |

### Round-7 F4 (`Important` — Lens 7 & 8: Strict `ReviewSendBranch` Identity & `exp_meta` from `rechecked`)
1. **Invariant:** Retry send admission and internal metadata verification must validate canonical `ReviewSendBranch` enum members by identity (`isinstance`/`is`), never accepting plain strings or mixing unchecked stored branches with re-evaluated branches.
2. **Sibling sweep:** Added `__post_init__` `isinstance(..., ReviewSendBranch)` enforcement on both `SelectedReviewItem` and `ReviewJobInternalMetadata` (`_review_models.py`); updated `recheck_before_send` (`review_input.py`) to check `re_sel.branch is not selected.branch`, rebuild `sel_refs` and `exp_meta` strictly from `rechecked` (not `job.selected_items`), and check `meta.branch is not exp_meta.branch` by identity (`is not`). Audited all remaining `StrEnum` checks in `_review_models.py` and `review_input.py`. Added construction & `object.__setattr__` plain-string bypass tests (`"resend"`, `"approved_new_recipient"`) across `SelectedReviewItem` & `ReviewJobInternalMetadata`; killed `drop_selected_branch_type_check`, `drop_metadata_branch_type_check`, `use_strenum_ne_for_selected_branch`, and `use_eq_for_meta_branch_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory enum identity checks without persistent writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Plain-string branch spoofs in restored/deserialized jobs fail closed cleanly. |
| 3. Old binaries, old data, version fences | `holds` | Canonical `ReviewSendBranch` enum members continue unchanged. |
| 4. Every path to the same invariant | `fixed here` | Enforced at `SelectedReviewItem`, `ReviewJobInternalMetadata`, `_build_internal_metadata`, and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checked prior to send admission and runner invocation. |
| 6. Authority, identity and scope | `holds` | Prevents spoofing `"approved_new_recipient"` vs `RESEND` disclosure branch. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects plain-string branches at construction (`INVALID_INPUT`) and on bypassed jobs (`source_unavailable`/`INVALID_INPUT`, `0` spawns). |
| 8. What actually left, and to whom | `fixed here` | `0` sends permitted when any branch flag lacks exact `ReviewSendBranch` identity. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Killed all 4 `ReviewSendBranch` identity/rebuild mutants cleanly. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §5, and §6. |

### Round-7 M1 (`Minor` — Lens 10: Isolated Dataset 2 Token Probes Using `ALT_CONFIG_DIGEST`, `MODEL_ALT`, `ACCOUNT_SECONDARY`)
1. **Invariant:** Negative token-exclusion tests for a scenario must isolate one single token per candidate using the actual scenario's live fingerprint/profile digests across both preparation and send recheck.
2. **Sibling sweep:** Updated `test_stage2_round6_...` lines 2588-2620 (`test_sp4_review_input.py`) to test `ALT_CONFIG_DIGEST`, `MODEL_ALT`, `ACCOUNT_SECONDARY`, and `items2[0].item_id` one token per candidate across both `prepare_review_job` and `recheck_before_send(..., fallback_candidates=[])`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Test isolation update without persistent mutation. |
| 2. Restore, rollback and migration rewind state | `holds` | Verified across both `prepare_review_job` and `recheck_before_send`. |
| 3. Old binaries, old data, version fences | `holds` | Tests Dataset 2's actual `ALT_CONFIG_DIGEST` Anthropic profile directly. |
| 4. Every path to the same invariant | `fixed here` | Covers every digest/ID token independently on `APPROVED_NEW_RECIPIENT`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Uses `last_verified_model_call_seq=30` so cutoff checks do not shadow. |
| 6. Authority, identity and scope | `holds` | Prevents cross-profile recipient digest & sibling ID disclosure. |
| 7. Fail closed at limits and on the unknown | `holds` | Each isolated token causes `DERIVED_FIELD_CARRYING_REF` / `source_unavailable`. |
| 8. What actually left, and to whom | `holds` | Positive twin sends exact `expected2` bytes with 0 leaked digests. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Each token independently fails if dropped (`drop_config_digest_token`, `drop_profile_digests_token`, `drop_item_id_token`). |
| 11. The document agrees with itself | `fixed here` | Recorded in §5 and §6. |

### Round-7 M2 (`Minor` — Lens 11: Align Fallback `material_refs` Order & Doc Digests With Tests)
1. **Invariant:** Documented ordered `material_refs`, byte counts, SHA-256 digests, and `window_digest` values must match test assertions and fixture outputs in exact element order.
2. **Sibling sweep:** Audited §2 (`Dataset 1–3`, `Exclusion Matrix` approved/unapproved/pre-job), §3, and §4 against live script execution of all fixture builders; corrected line 78 `material_refs` order to `(turn-1, obs-2, turn-extra-readable)` matching `test_sp4_review_input.py:442-446` (`turn-1` seq=2 precedes `obs-2` seq=5).
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Documentation consistency check only. |
| 2. Restore, rollback and migration rewind state | `not applicable` | No state machine change. |
| 3. Old binaries, old data, version fences | `not applicable` | Documentation alignment only. |
| 4. Every path to the same invariant | `holds` | Deterministic sequence ordering `(sequence, source_ref.id, item_id)` puts `turn-1` before `obs-2`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Documentation alignment only. |
| 6. Authority, identity and scope | `not applicable` | Documentation alignment only. |
| 7. Fail closed at limits and on the unknown | `not applicable` | Documentation alignment only. |
| 8. What actually left, and to whom | `not applicable` | Documentation alignment only. |
| 9. The world outside the daemon | `not applicable` | Documentation alignment only. |
| 10. Evidence and oracles | `holds` | Live-verified §2 hashes & ordered tuples match doc tables 1:1. |
| 11. The document agrees with itself | `fixed here` | Fixed line 78 `(turn-1, obs-2, turn-extra-readable)` and confirmed all §2 digests. |

### Round-7 M3 (`Minor` — Lens 6 & 11: Strict `source_ref.digest == actual` Scope Note for SP4-2 Fixture Scope)
1. **Invariant:** In SP4-2 pure-domain `fixture` scope (without live SQLite `CaptureEventRecord` assembly), `source_ref.digest == actual` stays strictly enforced (`review_input.py:278,314`), while SP4-1 must extend `ReviewCandidateItem`/digest checks alongside SQLite derivation verification when integrating any derived `OBSERVED_HANDOFF_ITEM` projection whose bytes differ from its backing `CaptureEventRecord` (clarified in §14 Round-8 M2).
2. **Sibling sweep:** Verified `review_input.py:278-279` (`_evaluate_candidate`) and `:314-315` (`_readable_binding_refs`) keep strict equality fail-closed; updated `prepare_review_job` docstring (`review_input.py`) and header Trust Boundaries, §2, §6, and §14 of `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md`.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure-domain boundary specification; runtime derivation sits in SP3/SP4-1. |
| 2. Restore, rollback and migration rewind state | `holds` | Strict `source_ref.digest == actual` prevents tampered handoff content across retries. |
| 3. Old binaries, old data, version fences | `holds` | Explicitly documents SP4-1 extension contract without weakening current fixture check. |
| 4. Every path to the same invariant | `holds` | Both `_evaluate_candidate` and `_readable_binding_refs` keep `source_ref.digest == actual` uniform. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Digest equality check + scope documentation only. |
| 6. Authority, identity and scope | `fixed here` | Preserves tamper resistance in `fixture` scope and documents SP4-1 extension boundary. |
| 7. Fail closed at limits and on the unknown | `holds` | Unbacked digest mismatches fail closed (`DIGEST_MISMATCH`). |
| 8. What actually left, and to whom | `holds` | `0` unverified observation bytes can leave under mismatched digests. |
| 9. The world outside the daemon | `holds` | Clearly assigns SQLite event->observation derivation verification to SP3/SP4-1 runtime. |
| 10. Evidence and oracles | `holds` | Digest mismatch exclusion test & `drop_mx_*` probes remain intact. |
| 11. The document agrees with itself | `fixed here` | `prepare_review_job` docstring and doc §0/§2/§6/§13/§14 align 1:1. |


---

## 14. Stage-2 Round-8 Codex Finding Remediation Notes (3-Part Fix Notes for `#83`)

### Round-8 F1 (`Important` — Lens 4, 5 & 6: Fresh Post-Run Snapshot via `post_run_policy_view_factory` in `execute_prepared_review`)
1. **Invariant:** Post-run fallback emission after an external runner failure, timeout, or non-spawn must read current policy, ACL, quarantine, tombstone, and expiry state from a fresh snapshot opened *after* the external runner returns, never reusing the pre-run snapshot passed into pre-send rechecking.
2. **Sibling sweep:** Added optional `post_run_policy_view_factory: Callable[[], ReviewPolicyStoreView] | None = None` to `execute_prepared_review` (`review_input.py`), invoked ONLY when building post-run fallback (`not res.spawned or res.timed_out or res.exit_code != 0`, raising `INVALID_INPUT` if a supplied factory returns `None`), replacing `live.policy_view` via `replace(live, policy_view=post_view)` before calling `_fb(...)` (which runs pre-refs `_manual_allowed_for`, `_readable_binding_refs`, and post-refs `_manual_allowed_for` against that fresh snapshot); checked `prepare_review_job` and `recheck_before_send` (each takes its own fresh `ReviewLiveContext` per invocation), and updated doc header/§2/§6. Added `HookedRunner` frozen-pre-run-snapshot vs fresh-post-run-factory tests across `exit_code=1` (ACL revocation), `timed_out=True` (quarantine, tombstone, expiry), `spawned=False` (`manual_submission_enabled=False` -> `blocked_by_policy`, `material_refs=None`), and clean-success/clean-fail positive twins; killed `drop_post_run_policy_view_factory`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure-domain callback interface; SQLite transaction boundaries sit in SP4-1 runtime. |
| 2. Restore, rollback and migration rewind state | `holds` | Fresh post-run snapshot picks up policy/ACL changes that landed during `runner.run`. |
| 3. Old binaries, old data, version fences | `holds` | Optional `post_run_policy_view_factory=None` default keeps existing callers compatible cleanly. |
| 4. Every path to the same invariant | `fixed here` | Both pre-send fallback (`recheck_before_send`) and post-run fallback (`execute_prepared_review`) resolve against fresh views rather than stale prior snapshots. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Eliminates TOCTOU stale-snapshot window across external `runner.run` timeouts, non-spawns, and non-zero exits without invoking the factory on clean success. |
| 6. Authority, identity and scope | `fixed here` | Enforces fresh `manual_submission_enabled`, ACL, quarantine, tombstone, and expiry on post-run `material_refs`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | A supplied `post_run_policy_view_factory` returning `None` raises `BrainError(INVALID_INPUT)`. |
| 8. What actually left, and to whom | `fixed here` | Revoked/quarantined/tombstoned/expired refs and `manual_submission_enabled=False` never leak stale `material_refs` post-run. |
| 9. The world outside the daemon | `fixed here` | Specifically models policy mutations landing in SQLite while external `runner.run` executes. |
| 10. Evidence and oracles | `fixed here` | Observed Round-8 RED (`TypeError: post_run_policy_view_factory`) -> GREEN across `exit_code=1`, `timed_out=True`, `spawned=False` + positive twins; killed `drop_post_run_policy_view_factory`. |
| 11. The document agrees with itself | `fixed here` | Docstrings and doc header/§1/§2/§4/§5/§6/§14 align 1:1. |

### Round-8 F2 (`Important` — Lens 4, 6 & 8: Canonical `(source_ref.kind, source_ref.id)` Tombstone Check in `_source_access_error`)
1. **Invariant:** Every source access evaluation across selection, pre-send confirmation, retry, and fallback ref collection must check tombstones on each candidate's canonical `(source_ref.kind, source_ref.id)` identity in addition to any distinct `(holder_kind, holder_id)` and all lineage refs.
2. **Sibling sweep:** Included `(item.source_ref.kind, item.source_ref.id)` in `holders` (`dict.fromkeys(((item.source_ref.kind, item.source_ref.id), (item.holder_kind, hid0), *((r.source.kind, r.source.id) for r in item.lineage)))`) inside `_source_access_error` (`review_input.py`); verified `_source_access_error` is shared by `_authorize_item_policy` (`_evaluate_candidate`, `_post_scan_confirm` in both `prepare_review_job` & `recheck_before_send`) AND `_readable_binding_refs` (`build_skill_review_fallback`, `fail_with_prelim`), and confirmed `is_quarantined`, `is_source_expired`, and `has_read_acl` already checked `item.source_ref` directly. Added `alt_holder_cand` (`holder_kind="handoff_holder"`, distinct `holder_id`, and own-repo lineage ref omitting `source_ref`) tested across `prepare_review_job` (`SOURCE_TOMBSTONED`), `build_skill_review_fallback`, and `execute_prepared_review` retry (`source_unavailable`, `0` spawns) + untombstoned positive twin; killed `drop_source_ref_tombstone_in_access_error`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure read-only tombstone evaluation without persistent writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Tombstoned primary event identities remain blocked on prepare, retry, and fallback. |
| 3. Old binaries, old data, version fences | `holds` | Existing `holder_kind`/`holder_id` and lineage tombstone checks remain preserved via ordered `dict.fromkeys`. |
| 4. Every path to the same invariant | `fixed here` | Single `_source_access_error` covers `_evaluate_candidate`, `_post_scan_confirm`, `recheck_before_send`, and `_readable_binding_refs`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Checked synchronously in prepare, retry recheck, post-scan confirm, and fallback ref collection. |
| 6. Authority, identity and scope | `fixed here` | Prevents alternate `(holder_kind, holder_id)` + separate lineage from bypassing canonical `(source_ref.kind, source_ref.id)` tombstones. |
| 7. Fail closed at limits and on the unknown | `holds` | Returns `SOURCE_TOMBSTONED` / `source_unavailable` (`0` spawns) and excludes from `material_refs`. |
| 8. What actually left, and to whom | `fixed here` | `0` tombstoned primary event refs leave outbound or appear in fallback `material_refs`. |
| 9. The world outside the daemon | `not applicable` | Fake policy store and fake runner only. |
| 10. Evidence and oracles | `fixed here` | Tested `prepare_review_job`, `build_skill_review_fallback`, and `execute_prepared_review` retry + positive twin; killed `drop_source_ref_tombstone_in_access_error`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §4, §5, and §6. |

### Round-8 M1 (`Minor` — Lens 4 & 6: Validate `meta.window_digest` Upfront in `recheck_before_send`)
1. **Invariant:** Pre-send verification must validate stored `window_digest` against the job's selected source references before any early failure gate can forward `internal_metadata.window_digest` into fallback.
2. **Sibling sweep:** Added upfront `if job.selected_items: sel0 = ...; pre_win = compute_review_window_digest(task_id=meta.task_id, session_ref=meta.session_ref, source_refs=sel0); if pre_win != meta.window_digest: raise invalid_input(...)` right after `binding_mismatch` (which never reads `meta.window_digest` and returns `fallback=None`) and before `_check_live_execution_gates` and candidate re-evaluation (`recheck_before_send`); aligned Round-6 `job_bad_ref` (`test_sp4_review_input.py:2544-2561`), which previously paired a non-`"event"` `SelectedReviewItem` with unaligned `prep_valid.job.internal_metadata`, to assert `BrainError(INVALID_INPUT)` with `0` spawns instead of shadowed early `source_unavailable`. Added tampered `meta.window_digest` assertions across `quota_exhausted`, `profile_unverified`, `post_session_review_disabled`, `blocked_by_policy`, and `source_unavailable` + positive twin; killed `drop_early_window_digest_check`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure pre-send metadata integrity verification without persistent state. |
| 2. Restore, rollback and migration rewind state | `holds` | Corrupted/replayed job metadata raises `INVALID_INPUT` prior to gate fallback emission. |
| 3. Old binaries, old data, version fences | `holds` | Uses canonical `REVIEW_WINDOW_DIGEST_SCHEMA_VERSION = 1` check identically upfront and post-eval. |
| 4. Every path to the same invariant | `fixed here` | Protects every early `fail(...)` path (`quota_exhausted`, `profile_unverified`, `post_session_review_disabled`, `blocked_by_policy`, `source_unavailable`) plus final verification. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Synchronous O(N) digest verification before policy/O9 gates run. |
| 6. Authority, identity and scope | `fixed here` | Prevents untrusted `meta.window_digest` from being surfaced in fallback `source_window_digest` on tampered jobs. |
| 7. Fail closed at limits and on the unknown | `holds` | Non-`"event"` or mismatched window refs raise `BrainError(INVALID_INPUT)` with `0` spawns. |
| 8. What actually left, and to whom | `holds` | `0` spawns and `0` fallbacks emitted carrying tampered `window_digest`. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Tested all 5 early gate failures + positive twin + updated Round-6 `job_bad_ref`; killed `drop_early_window_digest_check`. |
| 11. The document agrees with itself | `fixed here` | Updated §1, §2, §4, §5, §6, and §14. |

### Round-8 M2 (`Minor` — Lens 6 & 11: Clarify SP4-1 Extension Contract for Derived `OBSERVED_HANDOFF_ITEM` Digests)
1. **Invariant:** Documentation and docstrings must clearly state that SP4-2 `fixture` scope keeps strict `item.source_ref.digest == actual` equality (`review_input.py:278,314`), and SP4-1 cannot pass a differing backing `CaptureEventRecord` `source_ref.digest` unchanged until candidate/digest checks are extended alongside server-side derivation proof.
2. **Sibling sweep:** Updated `prepare_review_job` docstring (`review_input.py`) and doc header Trust Boundaries (`docs/...:8`), §2, §6, §13 Round-7 M3, and §14 M2 consistently.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Scope boundary documentation between SP4-2 pure domain and SP4-1 SQLite integration. |
| 2. Restore, rollback and migration rewind state | `holds` | Strict `source_ref.digest == actual` stays intact in SP4-2 `fixture` scope across retries. |
| 3. Old binaries, old data, version fences | `holds` | Explicitly avoids claiming baseline `33f017f` supports derived digests without schema/model extensions. |
| 4. Every path to the same invariant | `fixed here` | Consistent across `prepare_review_job` docstring, `review_input.py:278,314`, doc `:8`, §2, §6, §13, and §14. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Documentation contract clarification only. |
| 6. Authority, identity and scope | `fixed here` | Clarifies exact SP4-1 integration requirement (`ReviewCandidateItem` + digest + SQLite derivation proof). |
| 7. Fail closed at limits and on the unknown | `holds` | Differing `source_ref.digest` remains rejected with `DIGEST_MISMATCH`. |
| 8. What actually left, and to whom | `holds` | `0` unverified observation bytes can leave under mismatched digests. |
| 9. The world outside the daemon | `holds` | SQLite event->observation derivation belongs strictly to SP3/SP4-1 runtime. |
| 10. Evidence and oracles | `holds` | Digest mismatch tests remain enforced in `build_exclusion_matrix_dataset`. |
| 11. The document agrees with itself | `fixed here` | Header `:8`, `prepare_review_job` docstring, §2, §6, §13, and §14 match 1:1. |

### Round-8 M3 (`Minor` — Lens 10: Mutate Exact Slot-0 Candidate in `byp_sel` Branch Bypass Test)
1. **Invariant:** Single-field `StrEnum` bypass tests in `recheck_before_send` must clone the exact candidate at the tested `selected_items` index so only `branch` differs.
2. **Sibling sweep:** Checked both `byp_sel` and `byp_new` in `test_sp4_review_input.py:2927-2938`; updated `byp_sel` to construct from `prep_valid.job.selected_items[0].candidate` (`turn-1`) instead of `items[0]` (`obs-2`), preserving slot 0's `source_ref`, `lineage`, `internal_receipt_ids`, `window_digest`, and payload identically (`byp_new` already matched `p_single_new.job.selected_items[0].candidate`).
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | In-memory test oracle alignment without persistent state. |
| 2. Restore, rollback and migration rewind state | `not applicable` | Test fixture alignment with no state transition change. |
| 3. Old binaries, old data, version fences | `holds` | Slot-0 `turn-1` candidate and payload remain valid v1 bytes. |
| 4. Every path to the same invariant | `fixed here` | Both `byp_sel` (`RESEND`) and `byp_new` (`APPROVED_NEW_RECIPIENT`) mutate exact slot-0 candidates. |
| 5. Concurrency, shutdown and cutoffs | `holds` | `turn-1` passes sequence and time cutoffs cleanly. |
| 6. Authority, identity and scope | `holds` | Isolates `re_sel.branch is not selected.branch` identity rejection from duplicate-candidate masking. |
| 7. Fail closed at limits and on the unknown | `holds` | Plain-string `"resend"` fails with `source_unavailable` (`0` spawns). |
| 8. What actually left, and to whom | `holds` | `0` outbound sends on bypassed `branch`. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | With M1 upfront window check + M3 exact candidate, `byp_sel` specifically exercises `use_strenum_ne_for_selected_branch` unshadowed. |
| 11. The document agrees with itself | `fixed here` | Recorded in §5, §6, and §14. |

### Round-8 M4 (`Minor` — Lens 10: Split `APPROVED_NEW_RECIPIENT` Digest Leak Test Into Single-Digest Candidates Across Prepare & Recheck)
1. **Invariant:** Leak-exclusion tests for excluded siblings' `content_digest` and `model_exchange.item_digest` on `APPROVED_NEW_RECIPIENT` must isolate one digest per candidate across both `prepare_review_job` and `recheck_before_send(..., fallback_candidates=[])` alongside a clean positive twin.
2. **Sibling sweep:** Split `leak_new_dig` (`test_sp4_review_input.py:2873-2915`) into `leak_new_content_dig` (carries only `excl_content_dig`) and `leak_new_mx_dig` (carries only `excl_mx_dig`), verified both excluded alongside `expected2` sent for `items2[0]`, and ran `recheck_before_send(..., fallback_candidates=[])` on each individual candidate asserting `allowed_to_send is False and blocked_reason == "source_unavailable"`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory token isolation test without persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Excluded sibling digests stay blocked via `job.fallback_pool` across retries. |
| 3. Old binaries, old data, version fences | `holds` | Outbound payload schema unchanged (`expected2`). |
| 4. Every path to the same invariant | `fixed here` | Both `RESEND` and `APPROVED_NEW_RECIPIENT` now isolate single-digest probes across both `prepare_review_job` and `recheck_before_send(..., fallback_candidates=[])`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Uses `last_verified_model_call_seq=30` on recheck so cutoffs do not shadow. |
| 6. Authority, identity and scope | `holds` | Prevents excluded sibling `content_digest` and `mx.item_digest` disclosure on new-recipient egress. |
| 7. Fail closed at limits and on the unknown | `holds` | Each single-digest probe independently fails with `DERIVED_FIELD_CARRYING_REF` / `source_unavailable`. |
| 8. What actually left, and to whom | `holds` | Positive twin `items2[0]` sends exact `expected2`; `0` digest tokens escape. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Single-digest `APPROVED_NEW_RECIPIENT` probes pass prepare & recheck cleanly. |
| 11. The document agrees with itself | `fixed here` | Recorded in §5, §6, and §14. |


---

## 15. Stage-2 Round-9 Codex Finding Remediation Notes (3-Part Fix Notes for `#89`)

### Round-9 F1 (`Important` — Lens 1 & 4: Preserve `run_result` in `execute_prepared_review` on Post-Run Fallback Errors)
1. **Invariant:** Once an external runner executes and returns a `ReviewRunResult`, the execution outcome must always return that `run_result` for downstream quota and accounting settlement, failing closed without leaking `material_refs` if opening or reading the post-run policy snapshot raises.
2. **Sibling sweep:** Wrapped post-run `post_run_policy_view_factory()` invocation (`None` check + `replace(live, policy_view=post_view)`) and `_fb(...)` policy/ACL reads inside `execute_prepared_review` (`review_input.py`) in an isolated post-run handler returning `blocked_policy_fallback(live.task_id, live.session_ref, win_dig)` (`reason="blocked_by_policy"`, `material_refs=None`, `requires_agent_submission=False`, preserving `invoked=True`, `gate_outcome`, and `run_result`); moved `blocked_policy_fallback`, `build_internal_metadata`, `candidate_pool`, and `dedup_event_refs` to `_review_models.py` keeping both modules `<= 600` lines; checked pre-run `recheck_before_send` (unchanged because runner has not spawned yet). Added 12 `(runner, bad_factory)` combinations across `exit_code=1`, `timed_out=True`, `spawned=False` with `None` return, `sqlite3.OperationalError` snapshot open failure, `get_repo_policy` failure, and mid-`_readable_binding_refs` `has_read_acl` `OSError`, plus `ToggleFailRunner` failing `live.policy_view` directly when `post_run_policy_view_factory=None` alongside clean positive twin; killed `drop_post_run_fallback_exception_guard`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Preserves `run_result` once external execution occurred so §8.10 quota/accounting never loses spawned/timed-out attempts on post-run store read errors. |
| 2. Restore, rollback and migration rewind state | `holds` | Post-run fallback fails closed (`blocked_by_policy`, `material_refs=None`) rather than retrying or emitting stale refs. |
| 3. Old binaries, old data, version fences | `holds` | `SkillReviewFallback` schema (`to_dict()` omitting `material_refs`) and `ReviewSendExecutionOutcome` signature remain backwards compatible. |
| 4. Every path to the same invariant | `fixed here` | Protects both custom `post_run_policy_view_factory()` failures/returns and default `live.policy_view` post-run read failures equally across all runner failure modes. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Captures external `ReviewRunResult` immediately and degrades cleanly if SQLite is locked or busy post-run. |
| 6. Authority, identity and scope | `holds` | Requires explicit positive `manual_submission_enabled` verification to emit `material_refs`; falls back to `blocked_by_policy` (`None`) on any verification failure. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Factory returning `None`, `sqlite3.OperationalError`, `OSError`, `BrainError`, or unexpected read errors degrade fail-closed with `material_refs=None` and `requires_agent_submission=False`. |
| 8. What actually left, and to whom | `fixed here` | Zero `material_refs` emitted on fallback read failure while accurately reporting `res` for what was actually invoked. |
| 9. The world outside the daemon | `fixed here` | Models SQLite snapshot locks and post-run I/O faults occurring while/after the external runner ran. |
| 10. Evidence and oracles | `fixed here` | Observed Round-9 RED (`BrainError: post-run policy view factory returned None`) -> GREEN across all 12 `(runner, factory)` combinations + default-store `ToggleFailRunner` + positive twin; killed `drop_post_run_fallback_exception_guard`. |
| 11. The document agrees with itself | `fixed here` | Updated header `:9`, §1, §2, §4, §5, §6, and §15 cleanly. |

### Round-9 M1 (`Minor` — Lens 4 & 6: Verify `meta.window_digest` Upfront Even When `job.selected_items` Is Empty)
1. **Invariant:** Pre-send gating must validate stored `window_digest` against the job's selected event references—including the empty `()` set—before any early failure gate can forward `internal_metadata.window_digest` into fallback.
2. **Sibling sweep:** Removed the `if job.selected_items:` skip guard in `recheck_before_send` (`review_input.py`) so `sel0 = dedup_event_refs(s.candidate.source_ref for s in job.selected_items)` validates `compute_review_window_digest(..., source_refs=sel0) == meta.window_digest` for empty `()` as well as non-empty jobs (before `_check_live_execution_gates` or `no_eligible_material` runs; `binding_mismatch` stays ahead with `fallback=None`). Added empty-selection tampered `window_digest` tests under both `no_eligible_material` and `quota_exhausted` (via `recheck_before_send` and `execute_prepared_review`, `0` spawns) + valid empty-digest positive twin (`no_eligible_material`, exact empty `source_window_digest`); confirmed `drop_early_window_digest_check` kills cleanly.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless pre-send digest validation without disk persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Rejects jobs whose `selected_items` was stripped without matching empty `window_digest` as `INVALID_INPUT`. |
| 3. Old binaries, old data, version fences | `holds` | Uses canonical `REVIEW_WINDOW_DIGEST_SCHEMA_VERSION = 1` digest with `event_refs=[]` cleanly. |
| 4. Every path to the same invariant | `fixed here` | Protects empty `selected_items=()` jobs under both `no_eligible_material` and early `_check_live_execution_gates` failures identically to non-empty jobs. |
| 5. Concurrency, shutdown and cutoffs | `holds` | O(N) check (O(1) when empty) before policy/O9/quota checks. |
| 6. Authority, identity and scope | `fixed here` | Prevents unverified `meta.window_digest` forwarding on empty-selection fallbacks. |
| 7. Fail closed at limits and on the unknown | `holds` | Raises `BrainError(INVALID_INPUT)` with `0` spawns on tampered empty-selection `window_digest`. |
| 8. What actually left, and to whom | `holds` | `0` fallbacks leak tampered `window_digest` strings. |
| 9. The world outside the daemon | `not applicable` | Fake runner only. |
| 10. Evidence and oracles | `fixed here` | Tested empty-selection tampered digest under `no_eligible_material` & `quota_exhausted` + positive twin; killed `drop_early_window_digest_check`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §4, §5, §6, and §15. |

### Round-9 M2 (`Minor` — Lens 4 & 11: Deduplicate `sel_refs` Across `prepare_review_job` & `recheck_before_send`)
1. **Invariant:** Selected outbound reference tuples and job `window_digest` derivation must deduplicate distinct `ObjectRef`s in deterministic first-seen order consistently with `_readable_binding_refs`.
2. **Sibling sweep:** Added `dedup_event_refs` (`tuple(dict.fromkeys(refs))`) in `_review_models.py`, used in `prepare_review_job`, `recheck_before_send` (both upfront `sel0` and post-eval `sel_refs`), and `build_internal_metadata` (`source_refs`); verified `_readable_binding_refs` already deduplicates `refs` identically in sorted `(sequence, source_ref.id, item_id)` order. Added duplicate-eligible-candidate (`turn-1` + `turn-1-dup` sharing `source_ref`) parity test asserting `p_dup_ok.window_digest == p_dup_fail.window_digest` (agreeing with doc §2:33) and `source_refs == (turn_cand.source_ref, obs_cand.source_ref)` + clean `recheck_before_send` / `execute_prepared_review`; killed `drop_dedup_event_refs_in_prepare` and `drop_dedup_event_refs_in_recheck`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure deterministic sequence projection without persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Prepared and re-checked `window_digest` and `source_refs` agree deterministically across retries. |
| 3. Old binaries, old data, version fences | `holds` | Distinct-ref datasets remain bit-for-bit identical. |
| 4. Every path to the same invariant | `fixed here` | `_readable_binding_refs`, `prepare_review_job`, `build_internal_metadata`, and `recheck_before_send` all emit deduplicated `ObjectRef` tuples. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Deterministic sorted candidate order ensures order stability under duplicate candidates. |
| 6. Authority, identity and scope | `fixed here` | `meta.source_refs` matches canonical deduplicated `event_refs` hashed in `meta.window_digest`. |
| 7. Fail closed at limits and on the unknown | `holds` | `compute_review_window_digest` still rejects any non-`"event"` ref cleanly via `require_event_refs`. |
| 8. What actually left, and to whom | `holds` | Outbound items and internal `item_lineages` stay intact while `source_refs` and `window_digest` stay consistent. |
| 9. The world outside the daemon | `not applicable` | Pure domain projection & fake runner. |
| 10. Evidence and oracles | `fixed here` | Duplicate-candidate test aligns `p_dup_fail.window_digest == p_dup_ok.window_digest` and kills both dedup mutants. |
| 11. The document agrees with itself | `fixed here` | Doc §2:33 invariant now holds even with duplicate eligible items sharing a `source_ref`. |

### Round-9 M3 (`Minor` — Lens 7: Strict `mx.completed is not True` Check Aligned With `exposure.py:60`)
1. **Invariant:** Model exchange completion must be verified by exact boolean identity (`is not True`), never truthiness, so coerced or bypassed non-bool values fail closed as `UNKNOWN_EXPOSURE`.
2. **Sibling sweep:** Updated `_evaluate_candidate` (`review_input.py`) to check `mx.completed is not True` (matching `src/superbrain/domain/capture/exposure.py:59`) and hardened `appr.approved is not True or appr.revoked is not False` in `_check_new_recipient_lineage` (keeping `run_stage2_mutations` targets intact). Added bypassed `ModelExchangeProof.completed` probes (`"yes"` and `1`) with `declared_exposure=None` across `prepare_review_job` (`UNKNOWN_EXPOSURE` alongside valid `obs_cand`) and `recheck_before_send` (`source_unavailable`); killed `use_truthy_mx_completed`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory boolean identity check without persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Deserialized/bypassed non-bool `completed` values fail closed on prepare and retry. |
| 3. Old binaries, old data, version fences | `holds` | Standard `bool` `True`/`False` values behave identically. |
| 4. Every path to the same invariant | `fixed here` | Aligned `_evaluate_candidate` with `exposure.py:59` (`is not True`) and `prepare_review_job` + `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | O(1) identity check before policy store lookups. |
| 6. Authority, identity and scope | `holds` | Prevents truthy string/int flags from forging `SENT_TO_RECIPIENT` evidence. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Non-bool `"yes"` and `1` return `UNKNOWN_EXPOSURE` / `source_unavailable` with `0` spawns. |
| 8. What actually left, and to whom | `holds` | Zero items with non-bool `model_exchange.completed` can leave outbound. |
| 9. The world outside the daemon | `not applicable` | Pure domain check & fake runner. |
| 10. Evidence and oracles | `fixed here` | Killed `use_truthy_mx_completed` cleanly across both prepare & recheck. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §4, §5, §6, and §15. |

### Round-9 M4 (`Minor` — Lens 5 & 11: Clarify SP4-1/SP4-3 Orchestrator Reservation & Commit Locking Scope)
1. **Invariant:** Pure-domain SP4-2 documentation must explicitly assign concurrency and commit ordering between pre-send snapshot reads and external runner execution/commit (`§8.10:898-899`) to SP4-1/SP4-3 orchestrator locking rather than stateless SP4-2 fixture logic.
2. **Sibling sweep:** Added explicit `§8.10:898-899` orchestrator reservation/commit locking scope note at `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md:9`, §2, §6, and §15 M4.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Scope boundary documentation; reservation/commit journals live in SP4-1 runtime. |
| 2. Restore, rollback and migration rewind state | `holds` | SP4-2 `recheck_before_send` re-verifies pinned bindings/policy unconditionally per retry. |
| 3. Old binaries, old data, version fences | `holds` | Baseline `33f017f` `ReviewPolicyStoreView` read Protocol remains unchanged cleanly. |
| 4. Every path to the same invariant | `holds` | Snapshot/locking responsibilities cleanly separated between SP4-2 (`prepare_review_job`/`recheck_before_send`/`post_run_policy_view_factory`) and SP4-1 runtime. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Explicitly scopes SQLite snapshot vs concurrent policy commit locking (`§8.10:898-899`) to SP4-1/SP4-3 orchestrator. |
| 6. Authority, identity and scope | `fixed here` | Prevents misreading SP4-2 pure-domain `recheck_before_send` as providing cross-process SQLite commit locks. |
| 7. Fail closed at limits and on the unknown | `holds` | Preserves `fixture` scope label cleanly (`FIXTURE_SCOPE_LABEL = "fixture"`). |
| 8. What actually left, and to whom | `holds` | Pre-send recheck & post-run fallback snapshot rules remain intact. |
| 9. The world outside the daemon | `holds` | Concurrent policy commits between read and run/commit sit outside stateless pure-domain helpers. |
| 10. Evidence and oracles | `holds` | SP4-2 fixtures verify sequential pre-send & post-run revocations cleanly. |
| 11. The document agrees with itself | `fixed here` | Header `:9`, §2, §6, and §15 align 1:1 with `§8.10:898-899`. |


---

## 16. Stage-2 Round-10 Codex Finding Remediation Notes (3-Part Fix Notes for `#108`)

### Round-10 F1 (`Important` — Lens 4, 7 & 9: Distinct `policy_read_failed` + Static `diagnostic_code` on Post-Run Fallback Read Errors)
1. **Invariant:** Failed post-run snapshot opens or policy/ACL/quarantine reads in `execute_prepared_review` must preserve `run_result` fail-closed without leaking `material_refs` and emit a distinct static non-secret error diagnostic rather than downgrading silently into an explicit policy denial.
2. **Sibling sweep:** Added optional `diagnostic_code: str | None = None` on `ReviewSendExecutionOutcome` and replaced `blocked_policy_fallback` with `policy_read_failed_fallback` (`_review_models.py`) emitting `reason="policy_read_failed"`, `material_refs=None`, `requires_agent_submission=False`, paired with static `diagnostic_code="post_run_policy_read_failed"` in `execute_prepared_review` (`review_input.py`; note `#89` F1's earlier `blocked_policy_fallback` phrasing in §15 is superseded here); confirmed genuine `manual_submission_enabled=False` and missing `RepoPolicy` paths continue emitting `reason="blocked_by_policy"` with `diagnostic_code=None`, and pre-run `prepare_review_job`/`recheck_before_send` propagate unhandled store errors loudly because no `runner.run` attempt occurred yet (`§14.3:1428-1429`). Updated Round-9 `test_stage2_round9_...` post-run assertions to `policy_read_failed` / `post_run_policy_read_failed`, added `QuarantineErrStore` read failure + genuine `manual_submission_enabled=False` and missing `RepoPolicy` controls + clean positive twin in `test_stage2_round10_...`; killed `drop_policy_read_failed_diagnostic`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Preserves `run_result` once external execution occurred so §8.10 accounting never drops spawned/timed-out attempts on post-run store errors. |
| 2. Restore, rollback and migration rewind state | `holds` | Failed post-run store verification never falls back to stale `material_refs` (`None`, `requires_agent_submission=False`). |
| 3. Old binaries, old data, version fences | `holds` | `ReviewSendExecutionOutcome.diagnostic_code = None` default preserves existing caller unpacking/attribute contracts cleanly. |
| 4. Every path to the same invariant | `fixed here` | Both `post_run_policy_view_factory` errors/`None` returns and downstream `policy_view` (`get_repo_policy`, `has_read_acl`, `is_quarantined`, etc.) read errors emit `policy_read_failed` + `post_run_policy_read_failed` uniformly, distinct from `blocked_by_policy`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Degrades cleanly on post-run SQLite lock/busy without masking error telemetry. |
| 6. Authority, identity and scope | `holds` | Only verified explicit policy denial reports `blocked_by_policy`; unverified read errors report `policy_read_failed`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Rejects post-run store/factory errors fail-closed (`material_refs=None`, `requires_agent_submission=False`) with static diagnostic per `§14.3:1428-1429`. |
| 8. What actually left, and to whom | `fixed here` | Static diagnostic string only (never `str(exc)`), zero `material_refs`, and exact `run_result` preserved. |
| 9. The world outside the daemon | `fixed here` | Separates external SQLite/I/O failures post-run from explicit repository policy decisions cleanly. |
| 10. Evidence and oracles | `fixed here` | Observed Round-10 RED (`AttributeError: diagnostic_code`) -> GREEN across factory failures, `get_repo_policy`/`has_read_acl`/`is_quarantined` errors, and `blocked_by_policy` controls; killed `drop_policy_read_failed_diagnostic`. |
| 11. The document agrees with itself | `fixed here` | Header `:6/:9`, §1, §2, §4, §5, §6, and §16 align 1:1 (noting Round-9 `blocked_policy_fallback` upgrade). |

### Round-10 M1 (`Minor` — Lens 4 & 7: Validate `require_event_refs` Before `dict.fromkeys` in `dedup_event_refs`)
1. **Invariant:** Event-reference deduplication must validate element type and `"event"` kind before hashing into a set or dict so malformed unhashable inputs fail closed with `BrainError(INVALID_INPUT)` rather than escaping as `TypeError`.
2. **Sibling sweep:** Updated `dedup_event_refs` (`_review_models.py`) to materialize `items = tuple(refs)` and call `require_event_refs(items)` before `tuple(dict.fromkeys(items))`; verified all callers (`build_internal_metadata`, `prepare_review_job`, `recheck_before_send` upfront `sel0` and post-eval `sel_refs`) plus `compute_review_window_digest` (`require_event_refs` upfront). Added unhashable `dict`/`list` `source_ref` tests across `dedup_event_refs`, `build_internal_metadata`, `recheck_before_send` (normal `ctx` and `quota_remaining=0`), and `execute_prepared_review` (`0` spawns) + valid dedup positive twin; killed `dedup_before_require_event_refs`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure in-memory reference validation helper without persistence. |
| 2. Restore, rollback and migration rewind state | `holds` | Rehydrated malformed/corrupted `source_ref` entries fail cleanly with `BrainError(INVALID_INPUT)`. |
| 3. Old binaries, old data, version fences | `holds` | Valid `event` `ObjectRef`s deduplicate identically in first-seen deterministic order. |
| 4. Every path to the same invariant | `fixed here` | Direct `dedup_event_refs`, `build_internal_metadata`, `prepare_review_job`, `recheck_before_send` (upfront & post-eval), and `compute_review_window_digest` share `require_event_refs`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Fails upfront at `:524` before `quota_remaining=0` or policy lookups. |
| 6. Authority, identity and scope | `holds` | Rejects unhashable non-`ObjectRef` spoofs cleanly. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Converts unhashable `dict`/`list` refs into `BrainError(INVALID_INPUT)` instead of raw `TypeError`. |
| 8. What actually left, and to whom | `holds` | `0` spawns and `0` fallbacks emitted on malformed refs. |
| 9. The world outside the daemon | `not applicable` | Pure reference check & fake runner only. |
| 10. Evidence and oracles | `fixed here` | Verified `dict` and `list` unhashable refs across all 4 entry points + `quota_remaining=0`; killed `dedup_before_require_event_refs`. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §2, §5, §6, and §16. |

### Round-10 M2 (`Minor` — Lens 10: Independent Tests & Single-Fault Mutants for `appr.approved` & `appr.revoked` Bools)
1. **Invariant:** Each boolean identity guard in `NewRecipientApproval` authorization (`approved is True` and `revoked is False`) must be independently verified by positive and bypassed non-bool tests plus its own failing mutant.
2. **Sibling sweep:** Checked `_check_new_recipient_lineage` (`review_input.py:232`: `appr.approved is not True or appr.revoked is not False`); added `check_approval_bypass` in `test_stage2_round10_...` testing bypassed `approved in ("yes", 1)` and `revoked in (0, "", None)` across isolated `prepare_review_job`, mixed `RESEND` + `APPROVED_NEW_RECIPIENT` pool (`mix_resend` continues sending cleanly!), and `execute_prepared_review` recheck (`source_unavailable`, `0` spawns) + valid `approved=True, revoked=False` positive twin; killed single-fault mutants `use_truthy_appr_approved` and `use_truthy_appr_revoked`.
3. **Lens table (including new test surface):**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Stateless approval flag verification without disk writes. |
| 2. Restore, rollback and migration rewind state | `holds` | Non-bool coerced/deserialized `approved` or `revoked` fields fail closed across prepare and retry. |
| 3. Old binaries, old data, version fences | `holds` | Standard `bool` `True`/`False` approvals continue working cleanly. |
| 4. Every path to the same invariant | `fixed here` | Covered across solo `APPROVED_NEW_RECIPIENT` prepare, mixed `RESEND`+`APPROVED_NEW_RECIPIENT` prepare, and `recheck_before_send`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | O(1) identity check evaluated before lineage repo policy checks. |
| 6. Authority, identity and scope | `holds` | Prevents truthy `approved="yes"/1` or falsy `revoked=0/""/None` from granting egress approval. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Fails closed with `RECIPIENT_MISMATCH_UNAPPROVED` / `source_unavailable` (`0` spawns). |
| 8. What actually left, and to whom | `holds` | `0` outbound bytes leave on coerced approval flags while sibling `RESEND` items remain unaffected. |
| 9. The world outside the daemon | `not applicable` | Fake store & runner only. |
| 10. Evidence and oracles | `fixed here` | Independently kills `use_truthy_appr_approved` and `use_truthy_appr_revoked` with clean positive twin. |
| 11. The document agrees with itself | `fixed here` | Recorded in §1, §5, §6, and §16. |

### Round-10 M3 (`Minor` — Lens 11: Clarify §2:34 Outbound `mx.completed is True` vs Manual Fallback `local_capture` Rules)
1. **Invariant:** Documentation must keep the outbound `ModelExchangeProof` completion requirement (`mx is not None and mx.completed is True`) distinct from manual fallback `material_refs` selection (which admits readable local items such as `local_capture` without a `ModelExchangeProof`).
2. **Sibling sweep:** Checked `review_input.py:290-293` (`_evaluate_candidate`), `review_input.py:304-318` (`_readable_binding_refs`), and `docs/notes/2026-12-06-sp4-2-provenance-fallback-fixture.md:34`; rewrote §2:34 and updated §6 Lens 11 cleanly so both rules are stated separately and positively without inverted phrasing.
3. **Lens table:**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | `not applicable` | Pure documentation alignment of existing code behavior. |
| 2. Restore, rollback and migration rewind state | `holds` | Reflects exact prepare and retry selection rules cleanly. |
| 3. Old binaries, old data, version fences | `holds` | Existing behavior unchanged. |
| 4. Every path to the same invariant | `fixed here` | Separates `_evaluate_candidate` (`mx is not None and mx.completed is True`) from `_readable_binding_refs` (`local_capture` manual fallback refs). |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Documentation wording correction only. |
| 6. Authority, identity and scope | `holds` | Accurately scopes `local_capture` exclusion from outbound vs inclusion in manual fallback refs. |
| 7. Fail closed at limits and on the unknown | `holds` | Clarifies positive completion rule (`mx is not None and mx.completed is True`). |
| 8. What actually left, and to whom | `holds` | Accurately distinguishes outbound send eligibility from local manual fallback refs. |
| 9. The world outside the daemon | `not applicable` | Documentation alignment only. |
| 10. Evidence and oracles | `holds` | Existing `local_capture` fallback tests in Dataset 1 & Exclusion Matrix align with §2:34. |
| 11. The document agrees with itself | `fixed here` | Corrected §2:34 phrasing and aligned §6 Lens 11 & §16 M3 1:1 with `review_input.py:290-318`. |
