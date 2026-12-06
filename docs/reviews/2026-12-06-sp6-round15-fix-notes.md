# SP6 Parallel Work — Round-15 (Codex CLI) Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Audited Baseline vs Fix Commit:** Codex CLI Round-15 audited commit `e4948baa1e56e8ad93570239b92ab2647be7249a` (`e4948baa`); all code, fixture, and regression-test remediations landed in Commit 1 `8fa255339c9d1b43aa1e3a5b7174943f1b8cfdec` (`8fa25533`), followed by documentation/ledger synchronization in Commit 2 `f3b8501ceee5e6a5d3621a1c618be06b914d3f30` (docs-only, `git diff 8fa25533..f3b8501c -- src/ tests/` empty; subsequently amended in Round-16 for per-finding 11-lens tables, exact `.py` count `38`, and two-sided RED/mutation pins).
- **Coverage Mapping:** Codex CLI Round-15 surfaced **14 bundle-scoped findings (`7 P1 + 7 P2`) covering 13 unique defect topics (`7 P1 + 6 P2`)** (`CD-P2-2` and `AB-P2-1` both report snapshot-bound receipt parity across C/D and A/B).
- **Remediated Artifacts:** [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py), [`models.py`](../../src/superbrain/domain/measurement/holdout/models.py), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), [`metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py), [`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py), [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py), [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py), and SP6 design/review docs (`<= 500` lines across all `38` `.py` files on `8fa25533` / `f3b8501c`).

---

## Finding Fixes Across Streams A–D

### `CD-P1-1`: Revoked `PublicSkillId` Allowed Re-Export in Staging and Pre-Publish (`Lens #4`)

#### 1. Invariant
A `PublicSkillId` present in active policy revocations must be rejected at every staging and pre-publish boundary while remaining listed in outbound `revocations`.

#### 2. Sibling Sweep
Checked [`_stage_one_candidate`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`stage_public_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py); all three now reject `public_id in policy.revoked_public_ids` and `{r.public_id} & revoked_pids` with `RejectCode.SKILL_REVOKED`. Verified same-`public_name` v2 skill with altered filtered bytes publishes with a new `PublicSkillId` while keeping `pid1` revoked ([`test_cd_p1_1_revoked_public_id_blocked_in_staging_and_pre_publish`](../../tests/domain/test_sp6_review_round15.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Revocation checks execute deterministically before `commit_export_intent` or `emit_fn` runs. |
| 2. Restore, rollback and migration rewind state | holds | `revoked_public_ids` remains monotonically unioned across restores in `PolicyBundleState`. |
| 3. Old binaries, old data, version fences | holds | Reuses existing `RejectCode.SKILL_REVOKED` and `PolicyBundleState` schema without breaking retained records. |
| 4. Every path to the same invariant | fixed here | Enforced uniformly across `_stage_one_candidate`, `stage_public_bundle`, and `verify_pre_publish`. |
| 5. Concurrency, shutdown and cutoffs | holds | Synchronous set-membership check; zero background threads or blocking waits. |
| 6. Authority, identity and scope | holds | Revocation binds immutable `PublicSkillId` independently of mutable `public_name`. |
| 7. Fail closed at limits and on the unknown | holds | Any matching `PublicSkillId` fails closed (`RejectCode.SKILL_REVOKED`) rather than re-publishing under prior ID. |
| 8. What actually left, and to whom | holds | Revoked bundles never clear staging or pre-publish egress while outbound revocation tombstones stay intact. |
| 9. The world outside the daemon | holds | No external transport writes occur prior to passing pre-publish gates. |
| 10. Evidence and oracles | fixed here | Verified negative revoked staging/pre-publish cases plus positive v2 altered-bytes twin in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches Stream C design revocation granularity across `skill_id`, `SkillRef`, digest, and `PublicSkillId`. |

---

### `CD-P1-2`: Cold Restore Cleared Lock While Security Markers Remained Unverified (`Lens #2`)

#### 1. Invariant
Policy-store reconciliation after a cold restore that loses prior security markers may clear the egress lock only when owner-signed approval explicitly re-verifies or restores those security markers.

#### 2. Sibling Sweep
Checked [`LockHwmState`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`PolicyBundleState`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`commit_export_intent`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`restore_policy_store`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`_require_export_ready`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py). Cold restores (`live_policy=None` with `security_epoch_hwm > backup.security_epoch`) latch `security_markers_unverified=True` across repeated restores and require `security_markers_reverified=True` plus recovered markers bound in `reconcile_subject_id` before clearing (`BrainError(INTEGRITY_FAILURE)` otherwise), while warm restores keep live markers and unlock without re-verification flags ([`test_cd_p1_2_cold_restore_unverified_markers_fail_closed`](../../tests/domain/test_sp6_review_round15.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `commit_export_intent` and `_require_export_ready` fail closed whenever `security_markers_unverified` is latched. |
| 2. Restore, rollback and migration rewind state | fixed here | Cold `live_policy=None` restores latch `security_markers_unverified=True` across repeated restores until explicit recovery approval. |
| 3. Old binaries, old data, version fences | holds | `security_markers_unverified: bool = False` defaults compatibly alongside explicit schema version guards. |
| 4. Every path to the same invariant | holds | Enforced in `_reconcile.py`, `restore_policy_store`, `reconcile_policy_exports`, `_require_export_ready`, and `sp6_public_bundle.py`. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic state transitions; all Stream C modules kept `<= 500` lines by extracting `_reconcile.py`. |
| 6. Authority, identity and scope | fixed here | Owner `POLICY_CHANGE` `reconcile_subject_id` binds `security_markers_reverified` and recovered marker sets. |
| 7. Fail closed at limits and on the unknown | fixed here | Unverified cold marker loss raises `BrainError(INTEGRITY_FAILURE)` instead of clearing the lock. |
| 8. What actually left, and to whom | holds | Blocks public bundle egress until recovered quarantined/nonced/revoked markers are restored. |
| 9. The world outside the daemon | not applicable | Pure in-memory/stateful policy domain logic; no direct host filesystem or process mutation. |
| 10. Evidence and oracles | fixed here | Verified repeated cold restore, quarantine recovery, and warm-restore twin in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches Stream C restore-epoch design doc and Ledger §5.2 Lens #2. |

---

### `CD-P2-1`: Handover Claimed `Exact match` Between Stream C and Stream D `skill_publish` Gates (`Lens #11`)

#### 1. Invariant
Cross-stream integration documentation must distinguish shared approval metadata from each stream's distinct signed subject, acceptance inputs, and state outputs.

#### 2. Sibling Sweep
Audited [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.1, [`generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py), [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py), and [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py). Rewrote Ledger §5.1 (`Stream C <-> Stream D`) to detail both shared metadata (`SKILL_PUBLISH`, `HIGH`, `NONE`, `SIGNER_CHANNELS`) and exact differences: Stream D binds `(skill.full_ref, resource digests, skill_scope)`, checks Q25 + `project_content_clean=True`, and sets `skill_head_updated=True`, whereas Stream C binds `(target_destination, manifest_digest, source SkillRefs, filtered ResourceDigests)` and verifies rights/`O1`/revocations/`PrivacyFilter`/leak-scan without `project_content_clean`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Documentation clarification of existing separate approval contracts. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state or restore behavior changed. |
| 3. Old binaries, old data, version fences | not applicable | No wire or schema changes. |
| 4. Every path to the same invariant | holds | Documents both Stream C (`verify_pre_publish`) and Stream D (`c6-dynamic-publish-public`) paths accurately. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation change only. |
| 6. Authority, identity and scope | holds | Explicitly names each stream's distinct signed `subject_id` components. |
| 7. Fail closed at limits and on the unknown | holds | Clarifies that changing destination, manifest, filtered bytes, or revocations invalidates Stream C approval. |
| 8. What actually left, and to whom | holds | Preserves Stream C leak-scan/filter boundary distinction vs Stream D branch state. |
| 9. The world outside the daemon | not applicable | Pure design documentation alignment. |
| 10. Evidence and oracles | holds | Grounded directly in `oracle.py`, `generator.py`, and `exporter.py`. |
| 11. The document agrees with itself | fixed here | Replaced `Exact match` with `Adapter boundary note (not identical)` in Ledger §5.1. |

---

### `CD-P2-2` & `AB-P2-1`: Unpinned Snapshot Receipts, Overclaimed Round-13/14 Prose, and `d_esc` Mutation Phrasing (`Lens #10`)

#### 1. Invariant
Every RED, GREEN, mutation, and integrated gate receipt must identify the exact code snapshot, test/fixture snapshot, runtime environment, elapsed timing, command, and outcome.

#### 2. Sibling Sweep
Updated [`2026-12-06-sp6-round13-fix-notes.md`](2026-12-06-sp6-round13-fix-notes.md) L39 with an explicit superseding callout, revised [`2026-12-06-sp6-round14-fix-notes.md`](2026-12-06-sp6-round14-fix-notes.md) (`18af411b` `src/` vs `e4948baa` oracle snapshot, dropped global `0 P0/P1, Lenses 1-9 holds` overclaim, clarified `d_esc` in-place tail mutation), and pinned Ledger §6 + these Round-15 notes directly to Commit 1 `8fa25533` alongside both source and test/fixture snapshot IDs.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Audit provenance & documentation update only. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | No schema or binary compatibility change. |
| 4. Every path to the same invariant | holds | Synchronized receipts across Round-13, Round-14, Round-15 fix notes and Ledger §6. |
| 5. Concurrency, shutdown and cutoffs | holds | Verified accurate `38` SP6 `.py` file count on `8fa25533` / `f3b8501c`, all `<= 500` lines. |
| 6. Authority, identity and scope | not applicable | No permission logic changed. |
| 7. Fail closed at limits and on the unknown | not applicable | Provenance documentation only. |
| 8. What actually left, and to whom | not applicable | No egress change. |
| 9. The world outside the daemon | not applicable | Repository review docs only. |
| 10. Evidence and oracles | fixed here | Pinned `e4948baa:src`/`c12b4a9a:src` vs `8fa25533:tests` RED runs, `extra[:512]` mutation, and verbatim 12-file GREEN command. |
| 11. The document agrees with itself | fixed here | Resolved Round-13/14/15/Ledger contradictions and overclaims. |

---

### `AB-P1-1`: Default `MULTI_USER` Mode and Missing `deployment_mode` on Stream A Allowed Premature `"nhân quả"` (`Lens #7`)

#### 1. Invariant
Causal (`"nhân quả"`) labeling must fail closed to `"tương quan"` unless explicit `multi_user` deployment mode is supplied and validated alongside all passing statistical/quality gates.

#### 2. Sibling Sweep
Checked [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`build_holdout_report`](../../src/superbrain/application/sp6_holdout_report.py), [`LessonBenefitInput`](../../src/superbrain/domain/measurement/metrics/models.py), [`_compute_lessons`](../../src/superbrain/domain/measurement/metrics/__init__.py), [`parse_metrics_input`](../../src/superbrain/application/sp6_report.py), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). Both holdout entry points default to `DeploymentMode.SINGLE_USER` (`"tương quan"`), and Stream A `LessonBenefitInput` defaults `deployment_mode="single_user"` while requiring `"multi_user"` for `"nhân quả"` ([`test_ab_p1_1_deployment_mode_fails_closed_holdout_and_metrics`](../../tests/domain/test_sp6_review_round15.py)). *(Note: remaining doc/fixture prose mismatches caught in Round-16 were closed under `AB-R16-P2-2`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure evaluation logic over completed observations. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state persisted or restored. |
| 3. Old binaries, old data, version fences | fixed here | Legacy JSON/DTO inputs omitting `deployment_mode` safely default to `"single_user"` (`"tương quan"`). |
| 4. Every path to the same invariant | fixed here | Guarded uniformly across Holdout evaluator/application DTO and Stream A model/calculator/parser. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic computation; zero locks or threads. |
| 6. Authority, identity and scope | holds | Prevents single-user environments from claiming multi-user causal validity (`Q7`). |
| 7. Fail closed at limits and on the unknown | fixed here | Missing/non-`multi_user` `deployment_mode` fails closed to `"tương quan"` (`q7_single_user_deferred`). |
| 8. What actually left, and to whom | holds | Outbound report `evidence_label` cannot overclaim causality without explicit `multi_user`. |
| 9. The world outside the daemon | not applicable | Pure domain evaluation with fixture inputs. |
| 10. Evidence and oracles | fixed here | Positive `multi_user` and negative default/`single_user` twins in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Runtime matches Q7 `spec_pinned`; residual Stream A design-doc prose closed in Round-16 `AB-R16-P2-2`. |

---

### `AB-P1-2`: Simulator Used Task State Before Context Check and `run_policy_stream` Dropped `consistent_with_prior_task_delivery` (`Lens #6`)

#### 1. Invariant
Prior task assignments and arm maps may only be read or mutated after verifying `(principal_id, repo_id, checkout_id)` matches the task's established context, and stream aggregation must reflect record consistency.

#### 2. Sibling Sweep
Checked Option (i) and Option (ii) paths in [`HoldoutSimulator.assign_delivery`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`_finalize_work_record`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`run_policy_stream`](../../src/superbrain/domain/measurement/holdout/simulator.py), and [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) Lens #6. Context mismatches on `WORK` raise `BrainError(ErrorCode.IDENTITY_MISMATCH, "task context mismatch")` before arm assignment or counter updates; lawful `D-H3` mid-task deactivation keeps `consistent_with_prior_task_delivery=True`, while `run_policy_stream` propagates `not rec.consistent_with_prior_task_delivery` into `multi_delivery_consistent=False` ([`test_ab_p1_2_simulator_context_mismatch_rejects_without_pollution`](../../tests/domain/test_sp6_review_round15.py)). *(Note: `DISCOVER` context parity and evaluator transition parity were completed in Round-16 `AB-R16-P1-3` / `AB-R16-P1-4`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Rejection occurs before `_task_context` or assignment counters mutate. |
| 2. Restore, rollback and migration rewind state | holds | Context keys include immutable `principal_id`, `repo_id`, `checkout_id`. |
| 3. Old binaries, old data, version fences | not applicable | No persisted binary format changed. |
| 4. Every path to the same invariant | holds | Both Option (i) and Option (ii) `WORK` paths enforce pre-mutation context check; `DISCOVER` extended in Round-16. |
| 5. Concurrency, shutdown and cutoffs | holds | Single-threaded synchronous dict checks without side-effect leaks on error. |
| 6. Authority, identity and scope | fixed here | Cross-principal/repo/checkout `task_id` reuse raises `IDENTITY_MISMATCH` without polluting cooldown state. |
| 7. Fail closed at limits and on the unknown | holds | Rejects mismatched context deterministically rather than recording split state. |
| 8. What actually left, and to whom | holds | Prevents mismatched caller from learning or mutating focal arm allocation. |
| 9. The world outside the daemon | not applicable | Pure in-memory simulator. |
| 10. Evidence and oracles | fixed here | Tested Option (i)/Option (ii) context mismatch and `D-H3` vs arm-flip consistency in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` Lens #6 and `option_comparison_*.json` (`multi_delivery_consistent: true`). |

---

### `AB-P1-3`: Holdout `DeliveryRequest` & Replay Trusted Caller-Supplied `request_digest` (`Lens #4`)

#### 1. Invariant
Idempotent delivery replay and conflict detection must verify that `request_digest` equals the canonical hash of normalized request fields on every construction and delivery path.

#### 2. Sibling Sweep
Checked [`DeliveryRequest.__post_init__`](../../src/superbrain/domain/measurement/holdout/models.py), [`compute_request_digest_for_fields`](../../src/superbrain/domain/measurement/holdout/_validate.py), and [`HoldoutSimulator.assign_delivery`](../../src/superbrain/domain/measurement/holdout/simulator.py) (before both `DISCOVER` and idempotency lookup). Both model construction and `assign_delivery` enforce exact canonical digest binding (`BrainError(ErrorCode.INVALID_INPUT, "request_digest mismatch")` on spoofed digests, including mutated `DISCOVER` objects) ([`test_ab_p1_3_request_digest_bound_to_canonical_payload`](../../tests/domain/test_sp6_review_round15.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Canonical digest verification precedes idempotency cache lookup or delivery mutation. |
| 2. Restore, rollback and migration rewind state | holds | Digest commits full 4-tuple `LessonRef` including `revision_epoch`. |
| 3. Old binaries, old data, version fences | not applicable | No persisted schema version change. |
| 4. Every path to the same invariant | fixed here | Enforced both in `DeliveryRequest.__post_init__` and `HoldoutSimulator.assign_delivery` (`DISCOVER` + idempotency). |
| 5. Concurrency, shutdown and cutoffs | holds | O(candidates) canonical SHA-256 computation, bounded and synchronous. |
| 6. Authority, identity and scope | fixed here | Caller cannot forge matching `request_digest` across mutated payloads to trigger false replay. |
| 7. Fail closed at limits and on the unknown | fixed here | Spoofed or mutated `request_digest` raises `BrainError(INVALID_INPUT)`. |
| 8. What actually left, and to whom | holds | Replay returns identical prior assignment only on byte-for-byte canonical match. |
| 9. The world outside the daemon | not applicable | In-memory domain validation. |
| 10. Evidence and oracles | fixed here | Tested valid replay, payload conflict, and bypassed mutated `object.__setattr__` digest in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` §2 assignment/retry contract. |

---

### `AB-P1-4`: `redacted_skill_ids` Count-Only Guarantee Violated via Nominations & Receipts/Claims/Observed/Patches (`Lens #8`)

#### 1. Invariant
Skill IDs redacted on a delivery must contribute solely to redaction audit counters and never leak into derived delivery bindings, slices, or serialized report outputs.

#### 2. Sibling Sweep
Checked [`SkillDeliveryRecord.__post_init__`](../../src/superbrain/domain/measurement/metrics/models.py), `compute_metrics_oracle` / [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py), `send_receipts` (`DELIVERY` and `EXPLICIT`), `agent_claims`, `observed_skill_uses` (preserving non-redacted unattributed local matches while blocking `redacted_by_task` / `d_obs.redacted_skill_ids`), and `skill_patches`. Epoch-scoped same-`skill_id` behavior was verified across tasks so unredacted `epoch=1` survives while redacted `epoch=0` is absent from `skill_slices`, `query_skill_usage`, and full JSON ([`test_ab_p1_4_redacted_skill_id_never_leaks_to_slices_or_json`](../../tests/domain/test_sp6_review_round15.py)). *(Note: same-task cross-delivery isolation and `patch.target_ref` checks were tightened in Round-16 `AB-R16-P1-1`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure aggregation over recorded inputs. |
| 2. Restore, rollback and migration rewind state | holds | Preserves unredacted `revision_epoch=1` slice when `revision_epoch=0` was redacted. |
| 3. Old binaries, old data, version fences | not applicable | Additive filtering logic only. |
| 4. Every path to the same invariant | holds | Filters nominations, receipts, read acks, claims, observed uses, and patches; per-delivery vs unbound refinement closed in Round-16. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear pass over immutable tuples; kept `calculator.py <= 500` lines. |
| 6. Authority, identity and scope | holds | Redacted `skill_id` suppressed before slice aggregation and query projection. |
| 7. Fail closed at limits and on the unknown | holds | Redacted nominations never fabricate downstream receipt or usage records. |
| 8. What actually left, and to whom | fixed here | Redacted `skill_id` omitted from `skill_slices`, `query_skill_usage`, and serialized JSON while preserving audit count. |
| 9. The world outside the daemon | holds | Non-redacted unattributed local matches (`local_only_without_delivery=True`) remain isolated as `unattributed_local_digest_match_count`. |
| 10. Evidence and oracles | fixed here | Tested redacted nominations/receipts/claims/observed/slices/JSON + unredacted `epoch=1` twin in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches Stream A redaction privacy rules. |

---

### `AB-P1-5`: Inactive Holdout Row Excluded Delivery Exposure Evidence (`Lens #8`)

#### 1. Invariant
Non-`UNKNOWN` exposure evidence recorded against an `INELIGIBLE_INACTIVE` row must flag pipeline assignment integrity and count toward holdout leakage rather than being dropped.

#### 2. Sibling Sweep
Checked [`classify_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py) and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Any `INELIGIBLE_INACTIVE` row with `exposure_evidence` `READ_ACK` or `SERVED_ONLY` emits pipeline violation `"inactive_lesson_exposure_recorded"`, invalidates `pipeline_has_valid_assignments`, increments `exposure.holdout_leakage_count`, and triggers `"holdout_contamination"` when paired with holdout rows, while `ExposureEvidence.UNKNOWN` stays clean ([`test_ab_p1_5_inactive_row_exposure_triggers_violation_and_contamination`](../../tests/domain/test_sp6_review_round15.py)). *(Note: inactive-only tasks and `SHOW` isolation were separated from randomized `merged` rows in Round-16 `AB-R16-P1-2`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure batch evaluation. |
| 2. Restore, rollback and migration rewind state | holds | Evaluated per restore-safe 4-tuple `LessonRef`. |
| 3. Old binaries, old data, version fences | not applicable | Uses existing `ExposureEvidence` and `HoldoutArm` enums. |
| 4. Every path to the same invariant | holds | Checks both `READ_ACK` and `SERVED_ONLY` on `INELIGIBLE_INACTIVE`; `SHOW`/inactive-only isolation completed in Round-16. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear classification and aggregation. |
| 6. Authority, identity and scope | holds | `INELIGIBLE_INACTIVE` items remain excluded from ITT denominators. |
| 7. Fail closed at limits and on the unknown | fixed here | `ExposureEvidence.UNKNOWN` stays clean while any exposed inactive evidence fails pipeline integrity. |
| 8. What actually left, and to whom | fixed here | Inactive exposure surfaces `"inactive_lesson_exposure_recorded"` and `"holdout_contamination"`. |
| 9. The world outside the daemon | not applicable | Pure in-memory observation classification. |
| 10. Evidence and oracles | fixed here | Tested `READ_ACK`/`SERVED_ONLY` negative twins vs `UNKNOWN` positive twin in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` §2 leakage rule. |

---

### `AB-P2-2`: BH FDR vs Causal Claim Permission Mismatch Across Holdout Docs, Metrics Fixture, and Ledger (`Lens #11`)

#### 1. Invariant
Documentation, fixtures, and evaluators must distinguish passing quality gates (`nhân quả` permitted) from BH FDR `adjusted_p` thresholds separating `causal_benefit_supported`/`causal_harm_dormant_recommended` (`<= 0.05`) vs `causal_inconclusive_neutral` (`> 0.05`).

#### 2. Sibling Sweep
Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`> 0.05`), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json) and [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (`"arm_imbalance_srm"`), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`L216`, `L236`), and added `<30` complete arm + BH conclusion tests ([`test_ab_p2_2_bh_exact_alpha_boundary_and_complete_arm_floor`](../../tests/domain/test_sp6_review_round15.py)). *(Note: exact `adjusted_p == 0.05` two-sided assertion and DTO rounding removal were completed in Round-16 `AB-R16-P2-2`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure evaluation & doc parity. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | No schema version change. |
| 4. Every path to the same invariant | holds | Aligned `sp6-holdout-design.md` §2/table, `jev_cost_approvals_durability.json`, `sp6-metrics-report-oracle.md`, and Ledger §4.1/§5.1. |
| 5. Concurrency, shutdown and cutoffs | holds | Enforces `< 30` complete arm floor before causal claim unlocks. |
| 6. Authority, identity and scope | not applicable | No scope/identity change. |
| 7. Fail closed at limits and on the unknown | holds | `< 30` complete arms stays `tương quan`; `adjusted_p > 0.05` refuses `causal_benefit_supported`/`dormant_recommended`. |
| 8. What actually left, and to whom | holds | Outbound fixture & doc examples consistently fail closed on failed quality gates. |
| 9. The world outside the daemon | not applicable | In-memory evaluation and Markdown docs. |
| 10. Evidence and oracles | fixed here | Tested `<30` complete floor and borderline `adjusted_p > 0.05` in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | fixed here | Eliminated BH vs quality-gate conflict across Holdout doc, Metrics fixture/doc, and Ledger. |

---

### `AB-P2-3`: Multi-Collision `extra` Diverted Scan Oracle Exceeded Only 512 Total Keys Instead of 512 Diverted Entries (`Lens #10`)

#### 1. Invariant
Exhaustive scan verification over diverted colliding entries must test clean and secret entries placed beyond position `512` inside `extra` itself.

#### 2. Sibling Sweep
Updated [`test_round13_p2_same_target_multi_collision_exact_cap_parity`](../../tests/domain/test_sp6_review_round11.py) to use `keys_514` (`1` kept root entry + `513` colliding entries in `extra`, placing secrets beyond `extra[512]`) and verified in-memory RED failure under `extra[:512]`. Also checked `_apply_strict` and `_sp1_allows` parity on identical inputs.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure unit oracle strengthening. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state touched. |
| 3. Old binaries, old data, version fences | not applicable | No schema or wire changes. |
| 4. Every path to the same invariant | holds | Tests both clean `514`-key acceptance and tail secret rejection through SP1 and strict SP6. |
| 5. Concurrency, shutdown and cutoffs | holds | Completes well within suite budget without changing `_MAX_COLLISIONS` bounds. |
| 6. Authority, identity and scope | not applicable | No scope change. |
| 7. Fail closed at limits and on the unknown | holds | Verifies secrets beyond index `512` in `extra` still trigger `PRIVACY_FILTER_REJECTED`. |
| 8. What actually left, and to whom | holds | Prevents silent truncation of diverted colliding entries at index `512`. |
| 9. The world outside the daemon | not applicable | Pure in-memory privacy filter test. |
| 10. Evidence and oracles | fixed here | Observed `1 failed in 7.03s` RED under `for mk, mv in extra[:512]:` vs GREEN unmutated on `8fa25533`. |
| 11. The document agrees with itself | holds | Synchronized with Round-15 § Verification Receipts and Ledger §6. |

---

### `AB-P2-4`: Overstated Policy Decision Parity Claims & Weak Oracle Assertions (`Lens #11`)

#### 1. Invariant
Cross-artifact parity claims must state verbatim vs summarized fields precisely and back every claimed fixture with exact ID/status set assertions.

#### 2. Sibling Sweep
Clarified [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`L99`, `L235`), updated [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py) to assert exact expected per-fixture `A-P1..A-P6` ID sets plus doc §7 union parity, and updated [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py) (`D-H1..D-H10`) to assert exact per-fixture decision ID sets (`{D-H1..D-H3}`, `{D-H6, D-H8..D-H10}`, `{D-H4, D-H8}`) without duplicates or omissions. *(Note: Stream B per-case exact sets and exact C/D field-level scope were finalized in Round-16 `AB-R16-P2-4`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Test assertions & Ledger wording only. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | No schema changes. |
| 4. Every path to the same invariant | holds | Strengthened fixture-level assertions in Stream A and Stream B oracle suites. |
| 5. Concurrency, shutdown and cutoffs | holds | Kept `test_sp6_metrics_oracle.py` (`494`) and `test_sp6_holdout_oracle.py` (`499`) `<= 500` lines. |
| 6. Authority, identity and scope | not applicable | No permission change. |
| 7. Fail closed at limits and on the unknown | not applicable | Exact set equality rejects duplicate/extra/missing fixture IDs. |
| 8. What actually left, and to whom | not applicable | Internal oracle and doc audit. |
| 9. The world outside the daemon | not applicable | Pure fixture/doc verification. |
| 10. Evidence and oracles | fixed here | Stream A and Stream B fixtures enforce exact fixture-level ID sets in `8fa25533` pytest gate. |
| 11. The document agrees with itself | fixed here | Scoped Ledger verbatim claim away from summarized prose; further refined in Round-16. |

---

### `AB-P2-5`: Huge `int` `OverflowError` and `round(..., 6)` Underflow of `1e-7` Propensities (`Lens #7`)

#### 1. Invariant
Numeric domain/JSON validators must catch `OverflowError` as `BrainError(INVALID_INPUT)` and evaluate open-interval propensities without 6-decimal rounding collapse.

#### 2. Sibling Sweep
Updated [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py), [`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (`1e-12` tolerance and unrounded `OptionComparisonReportDto.holdout_probability`), verified with `10**400` and `1e-7` twins ([`test_ab_p2_5_overflow_int_and_small_propensity_parity`](../../tests/domain/test_sp6_review_round15.py)). *(Note: `2**-54` complement collapse, `SHOW` small-propensity edge, `:.6g` SRM formatting, and `simulate_trial_observations(true_effect=10**400)` were completed in Round-16 `AB-R16-P2-1`.)*

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure numeric validation & DTO projection. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | Preserves exact JSON/DTO structure without breaking consumers. |
| 4. Every path to the same invariant | fixed here | Caught `OverflowError` uniformly in Holdout `_validate.py`, Stream A `metrics/models.py`, and `sp6_report.py`. |
| 5. Concurrency, shutdown and cutoffs | holds | O(1) float/finite validations with zero allocation spikes on huge ints. |
| 6. Authority, identity and scope | not applicable | No identity change. |
| 7. Fail closed at limits and on the unknown | fixed here | `10**400` raises typed `BrainError(INVALID_INPUT)` and `1e-7` HOLDOUT propensity evaluates without underflow. |
| 8. What actually left, and to whom | holds | DTO preserves unrounded `holdout_probability` (`1e-7`) instead of corrupting to `0.0`. |
| 9. The world outside the daemon | not applicable | Pure in-memory calculation. |
| 10. Evidence and oracles | fixed here | Tested `10**400` rejection across validators and `1e-7` HOLDOUT twin in `test_sp6_review_round15.py`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` finite probability requirement. |

---

## Oracle Update Ledger

Updated pre-existing oracle assertions ONLY where existing assertions encoded a defect reported in Round-15:
1. [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py) (`c_bh` call): passed explicit `deployment_mode=DeploymentMode.MULTI_USER` because `evaluate_holdout_batch` now fails closed on `DeploymentMode.SINGLE_USER` (`AB-P1-1`).
2. [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py) (`L197` `d4` and `L459` `d_inact`): updated `consistent_with_prior_task_delivery` to `True` for lawful `D-H3` mid-task deactivation (`del-04` / `d_inact`, `INELIGIBLE_INACTIVE` with `delivered=False, in_denominator=False`), aligning with [`option_comparison_multi_lesson_multi_delivery.json`](../../tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json) (`multi_delivery_consistent: true`) while propagating inconsistent records in `run_policy_stream` (`AB-P1-2`).
3. [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py) (`d_c`): updated expectation from returning a record with `consistent=False` to raising `BrainError(ErrorCode.IDENTITY_MISMATCH)` before assignment or counter mutation (`AB-P1-2`).
4. [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json): added `"deployment_mode": "multi_user"` to the three fixture `lesson_benefits` cases (`AB-P1-1`) and replaced `"multiple_testing_bh_failed"` with `"arm_imbalance_srm"` on `lesson-failed-gate` (`AB-P2-2`).

---

## 11-Lens Integrated Summary Across Round-15 (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence Across Round-15 Remediation |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | `commit_export_intent` fails closed when `security_markers_unverified` is latched; `assign_delivery` validates `request_digest` and task context prior to mutating idempotency or delivery counters. |
| 2 | Restore, rollback and migration rewind state | `fixed here` | `security_markers_unverified` persists across repeated cold `live_policy=None` restores (`security_epoch_hwm > backup.security_epoch`) until `security_markers_reverified=True` and recovered markers are approved in `reconcile_subject_id`. |
| 3 | Old binaries, old data, version fences | `holds` | `LockHwmState` and `PolicyBundleState` default `security_markers_unverified: bool = False` compatibly while preserving schema version checks; Stream A `LessonBenefitInput` defaults `deployment_mode="single_user"`. |
| 4 | Every path to the same invariant | `fixed here` | Revoked `PublicSkillId` blocked in `_stage_one_candidate`, `stage_public_bundle`, and `verify_pre_publish`; canonical `request_digest` checked in both `DeliveryRequest` and `assign_delivery`; redacted IDs excluded across nominations, receipts, claims, observed uses, and patches. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Synchronous domain checks enforce context/digest invariants prior to mutating checkout counters; all `38` SP6 `.py` files on `8fa25533` / `f3b8501c` (`27` `src/` + `11` `tests/domain/`) checked `<= 500` lines (`OVER500=[]`). |
| 6 | Authority, identity and scope | `fixed here` | `HoldoutSimulator` rejects cross-principal/repo/checkout `task_id` reuse with `IDENTITY_MISMATCH` in both Option (i) and (ii); Stream C reconciliation binds recovered security markers into owner `POLICY_CHANGE` `subject_id`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Holdout and Stream A default to `single_user`; `OverflowError` (`10**400`) converts to `BrainError(INVALID_INPUT)`; unrounded `1e-12` propensity checks preserve valid `1e-7` settings; `513+` diverted keys fail closed. |
| 8 | What actually left, and to whom | `fixed here` | `redacted_skill_ids` never enter metrics slices/JSON; non-`UNKNOWN` exposure on `INELIGIBLE_INACTIVE` raises `"inactive_lesson_exposure_recorded"` and counts toward `holdout_leakage_count` / `"holdout_contamination"`. |
| 9 | The world outside the daemon | `holds` | Zero direct CLI/OS/schema changes; cold-restore marker recovery requires explicit owner manifest/marker verification before external egress unlocks. |
| 10 | Evidence and oracles | `fixed here` | Verified two-sided pre-fix RED (`e4948baa:src` / `c12b4a9a:src` vs `8fa25533:tests` + `extra[:512]`), post-commit Commit 1 `8fa25533` 4-gate pass (`ruff`, `mypy` 469 files, `lint-imports`, 12-file `pytest` `81 passed`), and per-fixture policy-decision set assertions. |
| 11 | The document agrees with itself | `fixed here` | Synchronized [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`2026-12-06-sp6-round13-fix-notes.md`](2026-12-06-sp6-round13-fix-notes.md), [`2026-12-06-sp6-round14-fix-notes.md`](2026-12-06-sp6-round14-fix-notes.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), and these Round-15 notes (`70` SP6 files / `38` `.py` on `f3b8501c`, `81` tests). |

---

## Verification & Mutation Receipts (`CODE_SHA = 8fa255339c9d1b43aa1e3a5b7174943f1b8cfdec`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Pre-fix RED (`git archive e4948baa:src` vs `8fa25533:tests/domain/test_sp6_review_round15.py` + `8fa25533:tests/fixtures/sp6`, zero repo edits):** `uv run --locked pytest -q <staged_e4948baa_src>/tests/domain/test_sp6_review_round15.py` -> **`8 failed, 1 passed in 0.42s`** (`CD-P1-1`, `CD-P1-2`, `AB-P1-1..P1-5`, `AB-P2-5` all failed RED; `test_ab_p2_2` passed against baseline code because `AB-P2-2` was a doc/fixture mismatch).
- **Pre-fix RED (`git archive c12b4a9a:src` vs `8fa25533:tests/domain/test_sp6_review_round11.py::test_round13_p2_same_target_multi_collision_exact_cap_parity` + `8fa25533:tests/fixtures`, zero repo edits):** `uv run --locked pytest -q <staged_c12b4a9a_src>/tests/domain/test_sp6_review_round11.py -k test_round13_p2_same_target_multi_collision_exact_cap_parity` -> **`1 failed in 1.50s`** (`PublicBundleError: invalid_input: rejected`).
- **In-Memory Mutation RED (`_apply_strict` in `8fa25533:src/superbrain/application/_sp6_bundle_privacy.py` mutated to `for mk, mv in extra[:512]:` vs `8fa25533:tests/domain/test_sp6_review_round11.py::test_round13_p2_same_target_multi_collision_exact_cap_parity`):** **`1 failed in 7.03s`** (`keys_514` tail secret `DID NOT RAISE PublicBundleError`), vs **GREEN** unmutated on `8fa25533`.
- **Post-Commit `8fa255339c9d1b43aa1e3a5b7174943f1b8cfdec` Gates:**
  - `uv run --locked ruff check --no-cache src tests scripts`: `rc=0`, `0.58s` (`All checks passed!`)
  - `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r16_c1_mypy`: `rc=0`, `18.63s` (`Success: no issues found in 469 source files`)
  - `uv run --locked lint-imports --no-cache`: `rc=0`, `0.73s` (`Contracts: 2 kept, 0 broken`; `Analyzed 208 files, 1308 dependencies`)
  - `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r16_c1_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py`: `rc=0`, `20.35s` wrapper (**`81 passed, 11 warnings in 18.80s`**; `0` SP6 warnings).
