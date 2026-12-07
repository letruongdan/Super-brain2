# SP6 Round-24 Review Remediation & Fix Notes (`sp6_parallel_work`)

**Commits on `sp6_parallel_work`:**
- **Baseline (Round-23 HEAD):** `5dfbfd8dcc58964b7f0e39e5a37b4f00e6152a25` (prior code/tests `102dfb156f960408e71f9ce949a4b597b72848c2`)
- **Commit R24-1 (Code & Tests Only):** `584b914350a7f2a8a6b1bdf223247d3ff1e22ed7`
- **Commit R24-2 / R24-3 (Design Docs, Handover Ledger & Round-23/24 Fix Notes Only):** `git diff 584b914350a7f2a8a6b1bdf223247d3ff1e22ed7..HEAD -- src/ tests/` empty

This document closes all three `P2` findings returned by the Round-24 independent `research` reviewer `792ac33d` (`P2-1`, `P2-2`, `P2-3`) following `skills/review-lens/SKILL.md` (`1. Invariant`, `2. Sibling Sweep`, `3. 11-Lens Table`).

---

## Round-24 Findings (`research` Subagent `792ac33d`)

### `P2-1`: Fail-Closed v1-to-v2 Schema Migration (`_schema.py`)

#### 1. Invariant
Schema migration from v1 to v2 public-bundle policy and lock snapshots must fail closed with `BrainError(ErrorCode.INVALID_INPUT)` on every missing required key, invalid enum value, non-string scalar coercion, mapping-key mismatch, wrong-type collection, or missing/null/scalar `compatible_resource_licenses` allowlist under non-`UNRESOLVED` `O1` decisions, without synthesizing or widening license allowlists from corrupt inputs.

#### 2. Sibling Sweep
Checked all parsers in [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L40-L315), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L234-L248), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L83-L122), [`reconcile_subject_id`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L198-L262), [`validate_policy_collections`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L469-L493), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L175-L236):
- Added strict helpers `_req_key`, `_req_str`, `_req_bool`, `_req_enum`, and `_parse_pairs` (`_schema.py:50-88`) plus `_parse_rmap` (`_schema.py:161-170`), eliminating silent `str(...)` coercions (`[True]`, `None`, integers), bare `KeyError` on missing keys (`store_id`, `owner_id`, `trust_generation`, `trust_generation_hwm`, `o1_policy`, `repo_id`, `created_at`, etc.), bare `ValueError` on invalid enums (`O1DecisionStatus`, `ExportIntentStatus`, `RevocationReasonCode`), and unsafe tuple unpacking across `revoked_skill_refs`/`revoked_public_ids`.
- Hardened `_parse_o1` (`_schema.py:91-109`) so `compatible_resource_licenses` falls back to `O1LicensePolicy(O1DecisionStatus.UNRESOLVED, None).compatible_resource_licenses` **only** when the key is omitted under `O1DecisionStatus.UNRESOLVED`; any explicit non-collection (`None`, scalar `"GPL-3.0"`, `{}`), non-string element (`[True]`, `[123]`), or omission under non-`UNRESOLVED` decisions (such as `OWNER_APPROVED`) fails closed with `BrainError(ErrorCode.INVALID_INPUT)` (`R24_C1..C4`).
- Hardened `_parse_repos` (`_schema.py:112-131`) to enforce `ks == val.repo_id` on pre-built `RepoExportPolicy` entries (`_schema.py:116-119`) as well as serialized dicts (`_schema.py:122-124`), and enforced uniform strict checks in `_parse_pid`, `_parse_sref`, `_parse_rmap`, `_parse_intent`, `_rev_entry`, and `migrate_v1_store_state`.
- Added parameterized fail-closed tests in [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L212-L243) covering all `O1` corrupt/null/scalar/bool/omitted variants, `unresolved` default vs explicit `None`/scalar, `RepoExportPolicy` + dict key mismatches, missing required keys, invalid enum values, and non-string timestamps (`R24_C1..C6` killed cleanly).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pure deterministic snapshot migration `migrate_v1_store_state` executes before store writes (`v2` fence remains intact). |
| 2. Restore, rollback and migration rewind state | fixed here | Corrupt v1 backup records can no longer install a permissive SPDX allowlist under `OWNER_APPROVED` on restore/migration (`R24_C1..C3`). |
| 3. Old binaries, old data, version fences | fixed here | Preserves legitimate v1 upgrades (incl. `unresolved` default `compat` & `reconciled-unemitted-seq-*` placeholders) while failing closed on malformed v1 fields (`R24_C1..C6`). |
| 4. Every path to the same invariant | fixed here | All `_schema.py` record parsers (`_parse_o1`, `_parse_repos`, `_parse_pid`, `_parse_sref`, `_parse_rmap`, `_parse_intent`, `_rev_entry`) share `_req_key`/`_req_str`/`_req_bool`/`_req_enum`. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear validation over serialized collections without unbounded retries or side effects. |
| 6. Authority, identity and scope | fixed here | `_parse_repos` enforces `k == repo_id` on both pre-built `RepoExportPolicy` objects and serialized dicts ahead of `PolicyBundleState`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing keys, unknown enums, scalar/null `compat`, `[True]`/`123` coercions, and invalid types fail deterministically with `BrainError(ErrorCode.INVALID_INPUT)` (never `KeyError`/`ValueError`). |
| 8. What actually left, and to whom | holds | Corrupt `O1` metadata can never expand `compatible_resource_licenses` before staging/export checks. |
| 9. The world outside the daemon | not applicable | Pure serialized snapshot parser without direct disk/network I/O. |
| 10. Evidence and oracles | fixed here | `PART 1A` `8/8` RED on `5dfbfd8d:src`, `PART 1B` `round23_cd.py` `RC=1`, `round23_cd.py:212-243`, and `R24_C1..C6` strict mutation kills verified. |
| 11. The document agrees with itself | fixed here | Documented strict fail-closed v1->v2 migration rules in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §5.1 (`:106`) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.2 (`:282`). |

---

### `P2-2`: Option-Comparison Per-Candidate Invariants, `DISCOVER` Delivery Checks & Pre-Assertion on `R23_B5`

#### 1. Invariant
Every fixture-driven option-comparison test must verify per-candidate arm, delivery, and denominator invariants uniformly across both Option (i) focal strategies (`top_rank_deterministic` and `uniform_eligible`) and Option (ii)—including `DISCOVER` active-`HANDOFF` delivery vs `LESSON` non-delivery and `INELIGIBLE_INACTIVE` non-delivery—and inactive-cohort isolation tests must assert expected evaluation membership explicitly rather than failing via `StopIteration`.

#### 2. Sibling Sweep
Checked [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py#L141-L218), [`option_comparison_multi_lesson_multi_delivery.json`](../../tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json), [`holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L422-L428), and [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L226-L230):
- Moved the per-request / per-candidate verification loop in `test_option_i_vs_option_ii_comparison_and_canonical_dto` (`test_sp6_holdout_oracle.py:141-157`) **outside** `if inv is not None:` so BOTH `top_rank_focal_vs_independent` (`top_rank_deterministic`) and `uniform_focal_vs_independent` (`uniform_eligible`) verify every candidate assignment across Option (i) and Option (ii).
- Zipped `zip(rq.candidates, rc.assignments, strict=True)` in `test_option_i_vs_option_ii_comparison_and_canonical_dto` (`L147-157`) and `zip(req.candidates, rec.assignments, strict=True)` in `test_retry_idempotency_multi_delivery_and_exclusions` (`L206-218`, `zip` block `L208-218`) to assert:
  - `PrepareTaskMode.DISCOVER`: `not rc.in_denominator`, `a.arm is HoldoutArm.OUT_OF_SCOPE_DISCOVER`, `not a.in_denominator`, and `a.delivered is (cand.kind is CandidateKind.HANDOFF and cand.lifecycle_state is LessonLifecycleState.ACTIVE)` (verifying `del-10`'s active `HANDOFF` delivers `True` while its co-occurring `LESSON` delivers `False`);
  - `cand.lifecycle_state is not LessonLifecycleState.ACTIVE`: `a.arm is HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered and not a.in_denominator` (`del-04` `quarantined`, `del-05` `dormant`);
  - Excluded (`EXCLUDED_ALWAYS_SHOW`) and `SKILL` (`NOT_ELIGIBLE_SKILL`) delivery and non-denominator invariants.
- Added `assert {e.lesson_ref for e in b_mix.evaluations} == {ref_in, ref_ok}` immediately before `next(...)` at `test_sp6_review_round23_ab.py:227`, verified by `R24_B5_RECHECK` failing cleanly with `AssertionError` (zero `StopIteration`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Per-candidate parity continues across both idempotent replay and second delivery on all requests. |
| 2. Restore, rollback and migration rewind state | holds | Candidate `LessonRef` 4-tuples preserve revision epoch cleanly across assignments. |
| 3. Old binaries, old data, version fences | holds | Strict `HoldoutPolicyMode` / `FocalSelectionStrategy` enums verified on every strategy case. |
| 4. Every path to the same invariant | fixed here | Both `test_option_i_vs_option_ii_comparison_and_canonical_dto` and `test_retry_idempotency_multi_delivery_and_exclusions` enforce identical per-candidate `DISCOVER`/inactive/excluded/`SKILL` rules. |
| 5. Concurrency, shutdown and cutoffs | holds | Deterministic assignments checked independently of candidate arm/reason ordering (inactive priority verified on `del-04`/`del-05`). |
| 6. Authority, identity and scope | fixed here | `DISCOVER` verifies `not in_denominator` alongside selective active-`HANDOFF` delivery vs `LESSON` suppression across both focal strategies. |
| 7. Fail closed at limits and on the unknown | fixed here | Pre-asserting `{ref_in, ref_ok}` at `round23_ab.py:227` fails via explicit oracle `AssertionError` rather than `StopIteration`. |
| 8. What actually left, and to whom | fixed here | Verifies `a.delivered` ground truth on both `DISCOVER` active handoffs/lessons and inactive (`not delivered`) candidates across `top_rank_deterministic` & `uniform_eligible`. |
| 9. The world outside the daemon | not applicable | Pure in-memory oracle simulator & evaluation assertions. |
| 10. Evidence and oracles | fixed here | Both `option_comparison_multi_lesson_multi_delivery.json` cases now execute full per-candidate invariant sweeps (`R24_B5_RECHECK` killed via `AssertionError`). |
| 11. The document agrees with itself | fixed here | Aligns test coverage directly with `sp6-holdout-design.md:117` ("per-candidate assignment verification across both Option (i) strategies & Option (ii)"). |

---

### `P2-3`: Design Doc `104-RECONCILE` Contradiction, Stream A Parity Text, Ledger Timings & Round-23 Citations

#### 1. Invariant
Every design table row, consolidated policy-parity summary, ledger verification timing, and fix-note `path:line` citation must match the implemented code, automated oracle assertions, and immutable test/receipt artifacts without internal contradictions or shifted line ranges.

#### 2. Sibling Sweep
Checked [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`:106-117`), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`:24-132, 268-308`), [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py#L84-L96), and session `scratch/mutation-receipts-r23.txt` receipt:
- Fixed `sp6-public-bundle-revocation.md:117` (`104-RECONCILE`), replacing contradicting ``plus `repo_policies` + `o1_policy` whenever `needs_reverify` `` with unconditional ``plus `repo_policies` + `o1_policy` unconditionally, and `security_markers_reverified=True` + `added_marker_count >= required_new_markers` whenever `needs_reverify` ``, matching `:106` and `revocation.py:462-469`.
- Corrected `sp6-handover-ledger.md` Stream A parity summaries (`:131` and `:270`, shifted from pre-R24 `:125`/`:264` and R24 `:126`/`:265`) from overstated `"A-P5 full text"` / `"A-P5 verbatim"` to the exact assertions checked in `test_sp6_metrics_oracle.py:84-96` + `round23_ab.py:323-324` (exact `A-P1` policy text, `A-P5` `"'unavailable' / unavailable"` & `"finite estimate+CI"`, `len(METRIC_DICTIONARY)==25` with exact `lesson_benefit_holdout` / `skill_agent_claimed` filter strings, and `10/10` `funnel_audit` fields), and corrected Round-23 `PART 1B`/`PART 1C` receipt timings (`0.50s`, `0.29s`, `1.75s` at `:308`, updated from pre-R24 `:299`) plus all Round-24 updated file line counts (`96` total files at `584b9143`, `_schema.py` `302L` then -> `313L` at `HEAD`, `test_sp6_holdout_oracle.py` `493L`, `round23_ab.py` `324L`, `round23_cd.py` `499L` then -> `500L` at `HEAD`).
- Updated every shifted `round23_ab.py`, `round23_cd.py`, and `_schema.py` citation in [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md) (`L20,23,38,49,50,52,80,98,109,112,142,145,146,161,172,174,189,191,204,207,222,233-237,248,253,260`) to match the exact committed `584b9143` line boundaries, and clarified `L270` blob SHAs as Commit R23-2 snapshot (`5dfbfd8d`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Documentation clarifies synchronous commit-before-emit + `UNEMITTED_WITHDRAWN` recovery without altering boundaries. |
| 2. Restore, rollback and migration rewind state | fixed here | `104-RECONCILE` table row now agrees unconditionally with §5.1 `:106` & `revocation.py:462-469` on warm/cold policy binding. |
| 3. Old binaries, old data, version fences | fixed here | §5.1 `:106` and ledger §5.2 `:282` document every `INVALID_INPUT` fail-closed condition in `migrate_v1_store_state`. |
| 4. Every path to the same invariant | holds | Both `sp6-handover-ledger.md:131` and `:270` state identical Stream A oracle parity coverage. |
| 5. Concurrency, shutdown and cutoffs | holds | Documentation edits only; runtime limits and invariants unchanged from Commit R24-1. |
| 6. Authority, identity and scope | fixed here | Unconditional `repo_policies` + `o1_policy` binding in `104-RECONCILE` matches signed `reconcile_subject_id` scope. |
| 7. Fail closed at limits and on the unknown | holds | All updated docs record exact `BrainError(ErrorCode.INVALID_INPUT)` and `INTEGRITY_FAILURE` fail-closed rules. |
| 8. What actually left, and to whom | holds | Ledger & Stream C design doc retain strict egress/privacy parity facts. |
| 9. The world outside the daemon | holds | Oracle callback boundaries vs SP1/host WAL/transport prerequisites stay explicitly separated. |
| 10. Evidence and oracles | fixed here | Round-23 timings (`0.50s`/`0.29s`/`1.75s`) and line ranges match `mutation-receipts-r23.txt` and `584b9143` source files verbatim. |
| 11. The document agrees with itself | fixed here | Eliminated self-contradictions across `sp6-public-bundle-revocation.md:117`, `sp6-handover-ledger.md:131,270,308`, and `2026-12-06-sp6-round23-fix-notes.md`. |

---

## Errata on Round-23 Fix Notes & Handover Ledger (Audited in Round 24)

1. **`2026-12-06-sp6-round23-fix-notes.md` (`test_sp6_review_round23_ab.py`, `test_sp6_review_round23_cd.py` & `_schema.py` line refs):** Updated shifted historical ranges across Lines `20,23,38,49,50,52,80,98,109,112,142,145,146,161,172,174,189,191,204,207,222,233-237,248,253,260` to exact `584b9143` function/block line boundaries (`_schema.py` `302L`, `round23_ab.py` `324L`, `round23_cd.py` `499L`).
2. **`sp6-handover-ledger.md` (pre-R24 `5dfbfd8d` lines `125, 264, 299` -> R24 `126, 265, 303` -> R28 `130, 269, 307` -> `HEAD` lines `131, 270, 308`):** Corrected Stream A `A-P5` full-text overstatement to exact clause/ID/metric-dictionary assertions verified in `test_sp6_metrics_oracle.py` + `round23_ab.py`, and aligned Round-23 `PART 1B`/`PART 1C` durations (`0.50s`, `0.29s`, `1.75s`) with `mutation-receipts-r23.txt`.
3. **`sp6-public-bundle-revocation.md:117`:** Removed stale `whenever needs_reverify` qualifier on `repo_policies` + `o1_policy`, aligning `104-RECONCILE` with `:106` and `revocation.py:462-469`.

---

## Verification, Pre-Fix RED & Mutation Receipts (`COMMIT1_R24_SHA = 584b914350a7f2a8a6b1bdf223247d3ff1e22ed7`)

- **Environment:** `Windows | Python 3.14.3 / 3.14.7 | ruff 0.17.3 | mypy 2.4.1 | pytest 9.2.0 | import-linter 2.15`
- **Updated Blob SHAs (`git hash-object` prior to Commit R24-3):**
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `4a07b712884fece8ba37b7580ffdd3f4ebaaf1e5` (`302` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `778f6ee41755b2fc6548869286c4a6916df7b5f0` (`186` lines)
  - `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`: `136362c246debca72bdb8c3e905431d2670015bf` (`302` lines)
  - `docs/design/sp6-handover-ledger.md`: `5bcf9da75ea56c3a8f735fca1d0646c9f0f26d1b` (`303` lines)
- **Round-24 Pre-Fix RED & Strict Single-Site Mutations (`5dfbfd8d:src` -> `584b9143:src` in isolated temp copies):**
  - `PART 1A` (`5dfbfd8d:src`, `8/8` pure API RED probes): `C1_o1_compat_scalar_str`, `C2_o1_compat_explicit_null`, `C3_o1_compat_bool_coerced`, `C4_o1_compat_omitted_approved`, `C5_unres_explicit_null_compat`, `C6_missing_required_key` (`KeyError: 'store_id'`), `C7_invalid_enum_value` (`ValueError: 'bogus'`), `C8_parse_repos_prebuilt_mismatch` (`accepted: dict`) -> `BEHAVIORAL_RED_COUNT=8/8`.
  - `PART 1B` (`5dfbfd8d:src` on `test_sp6_review_round23_cd.py`): **RC=1 (`1 failed, 3 passed in 0.67s`)**.
  - `PART 1C` (`584b9143:src` on `test_sp6_holdout_oracle.py`, `test_sp6_review_round23_ab.py`, `test_sp6_review_round23_cd.py`): **RC=0 (`18 passed in 1.46s`)**.
  - **`PART 2` (`7/7` strict single-site mutations on `584b9143:src`, `cnt == 1`, `survived=[]`):**
    - `R24_C1`: `_schema.py` permissive fallback on non-collection `compatible_resource_licenses` -> **RC=1 (`0` survived, `1.03s`)**.
    - `R24_C2`: `_schema.py` omitted `compatible_resource_licenses` allowed under `OWNER_APPROVED` -> **RC=1 (`0.45s`)**.
    - `R24_C3`: `_schema.py` `isinstance` guard bypassing explicit `None` under `UNRESOLVED` -> **RC=1 (`0.58s`)**.
    - `R24_C4`: `_schema.py` `_req_str` coerced via `str(raw)` -> **RC=1 (`0.35s`)**.
    - `R24_C5`: `_schema.py` `_req_key` leaked bare `KeyError: 'store_id'` -> **RC=1 (`0.47s`)**.
    - `R24_C6`: `_schema.py` `_req_enum` leaked bare `ValueError: 'bogus' is not a valid RevocationReasonCode` -> **RC=1 (`0.57s`)**.
    - `R24_B5_RECHECK`: `evaluator.py` `is_inact = False` killed explicitly by `AssertionError` at `test_sp6_review_round23_ab.py:227` (zero `StopIteration`) -> **RC=1 (`0.43s`)**.
- **Commit R24-1 (`584b914350a7f2a8a6b1bdf223247d3ff1e22ed7`) 4-Gate Check (`SP6_PY_COUNT=55`, `OVER500=[]`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF=''`):**
  - `ruff check` (`55` files) -> `rc=0` (`All checks passed!`)
  - `lint-imports` -> `rc=0` (`Contracts: 2 kept, 0 broken`; `215` files, `1346` deps)
  - `mypy` (`34` files) -> `rc=0` (`Success: no issues found in 34 source files`)
  - `pytest -q tests/architecture/test_imports.py <21 test_sp6_*.py>` -> `rc=0` (**`130 passed, 11 warnings in 17.37s`**; `0` SP6 warnings)
