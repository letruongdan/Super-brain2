# SP5 Parallel Work — Round 11 Remediation Fix Note

- **Target Commit:** Round 12 remediation commit on `sp5_parallel_work` (following R11 `3baf927f4d90457b7e0786536a94b874d7f155fc`)
- **Review Inputs Closed:** Codex CLI R11 (`codex-sp5-review-r11.md`: `R11-1`–`R11-8`) + Independent `research` subagent `b9ed34d2` R11 review (`Subagent R11-1`–`R11-2`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes `Invariant`, `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)
- **Documentation & Prior-Note Corrections (`R11-8`):**
  1. Corrects `docs/reviews/2026-12-06-sp5-parallel-r10-fix-note.md`: the `_check_parent_proofs` naming clarification applies to **`docs/reviews/2026-12-06-sp5-parallel-r9-fix-note.md` §6** (not §5). In code, merged-parent proof checks span `merge_lessons` (`conflict_and_merge.py`), `uc_proof_subject_error` (`_lifecycle_types.py`), and `_parent_confirmed_keys` (`conflict_and_merge.py` — which invokes `validate_approval_subject` on every merged parent confirmation proof, including merged parent `revision_epoch`).
  2. Corrects Stream A design references in `r10-fix-note.md` §9–§10 to point to the actual repository specification **`docs/design/sp5-a-offline-eval-spec.md`** (not `sp5-a-jev-policy-eval.md`).
  3. Preserves the explicit durability distinction in `docs/design/sp5-b-license-import-inventory.md` §4 & §5: `scripts/inventory_sp5_catalog.py::write_inventory_reports` performs serialized temp-file `fsync` + per-file `os.replace` swaps under `.inventory_sp5_catalog.lock` (`decisions` swapped last), while `load_verified_inventory_generation` enforces fail-closed mixed-generation detection (`BrainError(INTEGRITY_FAILURE)` on digest/timestamp mismatch) rather than cross-file automatic rollback.

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R11-1 | P2 | Detect restricted license acronyms (`GPL-3.0`, etc.), `"Proprietary"`, and `"all rights reserved"` on degraded Markdown body fallbacks (`depth_exceeded` & `ambiguous_tilde_text`) without promoting permissive SPDX; prevent `UNRECOGNIZED_LABEL` SPDX fallback pollution when no SPDX header exists | Fixed & tested |
| Codex R11-2 | P2 | Eliminate quadratic backtracking in `_has_standalone_mit_line` (replacing `_STANDALONE_MIT_RE` in `extract_license_file_labels`) while keeping standalone-line MIT matching (incl. `MIT License(MIT)`) and substring rejection (`submit`/`permit`) | Fixed & tested |
| Codex R11-3 | P2 | Validate complete resulting `(*lesson.proof_lineage, new_proof)` via `verify_lesson_proof` in `reactivate_from_dormant` before emitting `LessonTransitionResult` (closing stale/corrupt existing `USER_CONFIRMED` proofs on both `PREFERENCE` and `TECHNICAL` dormant lessons) | Fixed & tested |
| Codex R11-4 | P2 | Make `expected_lesson_revision_epoch` mandatory in `validate_approval_subject` (`"rejected_missing_lesson_revision_epoch"`), require `merged_from_epochs` to cover every `merged_from` parent in `LessonProvenance`, `merged_target_map`, and `_collect_subject_targets`, and document pre-deployment v1 schema/digest boundary in `sp5-c-lesson-lifecycle-oracle.md` | Fixed & tested |
| Codex R11-5 | P2 | Move `commit_budget_admission` and `_policy_stop` (`is_restricted`) out of `_concurrency_lock`, and re-verify live snapshot (`_live_snap_stop`) and `deadline_ns` after `is_restricted` and after slot acquisition before transport dispatch | Fixed & tested |
| Codex R11-6 | P2 | Fail closed on CPython `int_max_str_digits` `ValueError` in both `extract_manifest_license_values` (`(UNRECOGNIZED_LABEL,)`) and `load_verified_inventory_generation` (`BrainError(INTEGRITY_FAILURE)`) | Fixed & tested |
| Codex R11-7 | P2 | Consolidate canonical `contains_host_path` (`_HOST_PATH_RE`, covering `C:\`, `\\` & `//` UNC, POSIX prefixes incl. `(/...)`/`:...`, `file://`) in `ports/catalog_import.py` across `ProvenanceRecord`, scanner (`_sanitize_external_name`, `_build_entry`, `_build_decisions_report`), and full `InventoryEntry`/`BundledResourceSpec`/`DecisionNeededEntry` `__post_init__` bounds | Fixed & tested |
| Codex R11-8 | P3 | Tighten oracles across R10/R11 tests: 2nd direct-UC proof digest check, separate `cur_pol` vs `final_pol` vs `revision_epoch`-only peer swap, unambiguous deep JSON `(UNRECOGNIZED_LABEL,)`, CPython 3.14 `RecursionError` object-depth trigger, BOM/CRLF/space/empty/unclosed frontmatter assertions, and fix-note doc/section accuracy | Fixed & tested |
| Subagent R11-1 | P2 | Resolve all 5 strict `mypy --no-incremental` errors across `test_sp5_jev_policy.py` and `test_sp5_catalog_import.py`; gate suite now verifies full `uv run --locked mypy --no-incremental` (588 files, 0 errors) | Fixed & tested |
| Subagent R11-2 | P3 | Replace tautological `len(...) >= 0` check at `test_sp5_catalog_import.py:2472` with exact round-trip equality assertions against `ag_r10`, `rep_r10`, `dec_r10`, and 3 verified digests | Fixed & tested |

---

## Verification Gate Summary (Post-Final Edit)

- `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
- `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 588 source files`)
- `uv run --locked lint-imports` -> **EXIT 0** (`Analyzed 293 files, 1942 dependencies`, `Contracts: 2 kept, 0 broken`)
- `uv run --locked pytest -q tests/domain/test_sp5_*.py` -> **EXIT 0** (`99 passed`)
- `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` -> **EXIT 0** (`740 passed, 12 skipped`)
- O6 fixture determinism (`scripts/inventory_sp5_catalog.py --output-dir docs/notes/sp5-fixtures --generated-at "2026-12-06T07:42:00Z"`) -> **EXIT 0** (`O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False`, `OVER_600=[]`)

---

## Detailed 3-Part Fix Notes

### 1. Codex R11-1 — Restricted Acronym & Proprietary Signal Preservation on Degraded Markdown Body Paths

- **Invariant:** Any fallback body scan activated when structured Markdown fence stripping degrades must surface the same restricted or proprietary license signals as normal body scanning without ever elevating permissive rights.
- **Sibling sweep:** Audited `_license_evidence.py` (`extract_markdown_body_restricted_labels`, `extract_spdx_headers`, `extract_license_file_labels`, `reconcile_bundle_license_bytes`), `src/superbrain/domain/catalog/_markdown_fence.py` (`scan_markdown_fences`), and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_classify_bundled_resource_license`). In `extract_markdown_body_restricted_labels`, degraded paths (`scan.depth_exceeded` raw text and `scan.ambiguous_tilde_text`) now invoke `detect_body_restricted_labels(chunk, include_acronyms=True)` plus explicit `"proprietary"` and `"all rights reserved"` checks. In `_detect_skill_license`, restricted body clauses are evaluated before SPDX header inspection so fallback `UNRECOGNIZED_LABEL` does not pollute clause lists when `"spdx-license-identifier:"` is absent. Both scanner (`SKILL.md` + bundled `.md` assets) and importer (`validate_import_candidate`) invoke these shared helpers.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (stateless pure parsing of in-memory text).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs across all 448 + 190 fixtures remain bit-identical).
  3. Old binaries / version fences: `not applicable` (in-memory string inspection only).
  4. Every path to the same invariant: `fixed here` (both `SKILL.md` and bundled Markdown assets across scanner and importer run `extract_markdown_body_restricted_labels` and `reconcile_bundle_license_bytes`).
  5. Concurrency, shutdown & cutoffs: `holds` (scans remain linear O(N) over input characters).
  6. Authority, identity & scope: `fixed here` (degraded `~~~foo~~~` and depth-`70` lists containing standalone `GPL-3.0-only`, `Proprietary`, or `All rights reserved` cannot retain permissive `MIT` status).
  7. Fail closed at limits & unknown: `fixed here` (when parser nesting limit `64` or tilde ambiguity degrades stripping, permissive headers fail closed as `UNKNOWN` while restricted signals force `RESTRICTED`).
  8. What actually left & to whom: `fixed here` (importer `validate_import_candidate` rejects degraded restricted `SKILL.md` and `references/guide.md` with `RightClassification.RESTRICTED`).
  9. The world outside the daemon: `holds` (resists adversarial Markdown obfuscation inside untrusted bundles).
  10. Evidence & oracles: `fixed here` (`test_r11_catalog_license_json_and_path_hardening` verifies direct helper, scanner, bundled asset, importer parity, and positive fenced twin).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §3.1 already specifies raw restricted-clause scanning on depth overflow and ambiguous tilde spans).

### 2. Codex R11-2 — Linear-Time Standalone MIT Detection in Legal Files

- **Invariant:** Every pattern matcher used during untrusted license-text extraction must run in linear time with respect to input size regardless of whitespace or newline repetition.
- **Sibling sweep:** Inspected every regex in `_license_evidence.py` (`_LGPL_RE`, `_GPL_RE`, `_GNU_GPL_RE`, `_PROPRIETARY_WORD_RE`, `_STANDALONE_MIT_RE`) and `_markdown_fence.py`. Only `_STANDALONE_MIT_RE` used multiline `^\s*` backtracking across consecutive blank/whitespace lines; replaced with line-by-line `_has_standalone_mit_line(folded)` splitting whitespace in O(N) and matching both `"mit license (mit)"` and `"mit license(mit)"` forms. All remaining token regexes are bounded short-prefix scans; existing 5k/40k list-marker checks in `test_sp5_catalog_import.py` confirm parser O(N) as well.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure parsing helper).
  2. Restore, rollback & migration: `holds` (O6 fixture generation matches with 0 byte diff).
  3. Old binaries / version fences: `not applicable` (pure text scanner).
  4. Every path to the same invariant: `fixed here` (`extract_license_file_labels` is shared by scanner legal-file detection and importer notice/license byte reconciliation).
  5. Concurrency, shutdown & cutoffs: `fixed here` (5x whitespace-line increase across 20k vs 100k lines scales linearly without ReDoS stall).
  6. Authority, identity & scope: `holds` (words like `"submit"` or `"permit"` still never trigger `"MIT"`, while `"The MIT License (MIT)"` and `"MIT License(MIT)"` with arbitrary line whitespace match cleanly).
  7. Fail closed at limits & unknown: `holds` (unrecognized prose returns `()`).
  8. What actually left & to whom: `holds` (no change to outbound payload structure).
  9. The world outside the daemon: `holds` (prevents algorithmic complexity DoS via crafted multi-hundred-KB legal files up to `2 MiB`).
  10. Evidence & oracles: `fixed here` (`test_r11_catalog_license_json_and_path_hardening` measures 20k vs 100k blank/tab lines ending in MIT plus `"MIT License(MIT)"` and negative substring twins).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 linear-cost guarantees hold across `extract_license_file_labels` as well as Markdown fence parsing).

### 3. Codex R11-3 — Full Resulting Lineage Verification on Dormant Lesson Reactivation

- **Invariant:** Transitioning a dormant record back into active review must verify that the complete resulting proof lineage complies with store, digest, trust-generation, and epoch constraints before emitting a transition or ledger entry.
- **Sibling sweep:** Audited every lesson lifecycle entry point across `src/superbrain/domain/lessons/lifecycle.py` (`verify_and_queue_conflict_check`, `evaluate_lesson_lifecycle_oracle`, `reactivate_from_dormant`, `demote_to_dormant`, `suspend_lesson`, `revoke_lesson`, `supersede_lesson`) and `src/superbrain/domain/lessons/conflict_and_merge.py` (`run_conflict_review`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, `merge_lessons`, `evaluate_lesson_egress`, `send_egress_lesson_batch`). `verify_and_queue_conflict_check`, `evaluate_lesson_lifecycle_oracle`, `reactivate_from_suspended`, and `run_conflict_review` already validate full proof lineage (`evaluate_serving_eligibility` / `verify_lesson_proof`). Only `reactivate_from_dormant` previously validated only `(new_proof,)` while appending onto unchecked `lesson.proof_lineage`. Now `reactivate_from_dormant` also executes `lin_ver = verify_lesson_proof(lesson, (*lesson.proof_lineage, new_proof), ...)` and rejects invalid resulting lineages with `BrainError(ErrorCode.INVALID_INPUT, f"dormant reactivation lineage invalid: {lin_ver.reason_code}")` prior to `_transition`.
- **Lens table:**
  1. Crash between durable steps: `holds` (domain transition function is atomic in-memory; rejects before returning `LessonTransitionResult` or `LessonLedgerEntry`).
  2. Restore, rollback & migration: `fixed here` (dormant records persisted prior to a `trust_generation` bump or lineage corruption cannot smuggle stale `USER_CONFIRMED` proofs across reactivation).
  3. Old binaries / version fences: `holds` (`verify_lesson_proof` enforces full current schema and epoch/store/trust rules across all lineage proofs).
  4. Every path to the same invariant: `fixed here` (`PREFERENCE` dormant and `TECHNICAL` dormant with existing `USER_CONFIRMED` proofs both reject corrupt digest, mismatched epoch, or stale `trust_generation` in prior `proof_lineage`).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous pure transition validation).
  6. Authority, identity & scope: `fixed here` (old confirmation approvals cannot bypass live store/generation/epoch authority during reactivation).
  7. Fail closed at limits & unknown: `fixed here` (`not lin_ver.verified` raises `BrainError(INVALID_INPUT)` with zero state transition).
  8. What actually left & to whom: `holds` (invalid reactivated lessons never reach `PENDING_CONFLICT_CHECK` or downstream conflict/egress paths).
  9. The world outside the daemon: `holds` (defends against replayed or tampered stored `proof_lineage` records).
  10. Evidence & oracles: `fixed here` (`test_r11_lesson_lifecycle_and_conflict_hardening` covers corrupt digest, wrong epoch, stale `trust_generation` across both `PREFERENCE` and `BUGFIX` dormant records, plus clean positive twins).
  11. The document agrees with itself: `fixed here` (`docs/design/sp5-c-lesson-lifecycle-oracle.md` §1.2, §4, and §5 document dormant reactivation full-lineage verification).

### 4. Codex R11-4 — Mandatory Revision Epoch Binding Across Approval Helpers, Merge Provenance & Pre-Deployment Boundary

- **Invariant:** Every approval verification helper and merged-provenance container must require explicit target revision epochs across all ancestors and subjects without implicit zero defaults.
- **Sibling sweep:** Audited `src/superbrain/ports/lessons.py` (`LessonApprovalEvidence`, `LessonProvenance.__post_init__`, `LessonProofRecord.proof_digest`, `record_to_dict`), `src/superbrain/domain/lessons/_lifecycle_types.py` (`merged_target_map`, `uc_proof_subject_error`, `check_user_confirmed_admission`), `src/superbrain/domain/lessons/lifecycle.py` (`validate_approval_subject`, `validate_approval_tuple`, `_verify_user_confirmed_proof`, `verify_lesson_proof`, `evaluate_serving_eligibility`), `src/superbrain/domain/lessons/conflict_and_merge.py` (`_collect_subject_targets`, `_parent_confirmed_keys`, `merge_lessons`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, `revoke_lesson`), and `docs/design/sp5-c-lesson-lifecycle-oracle.md`. All call sites and helper defaults now fail closed: `validate_approval_subject` returns `"rejected_missing_lesson_revision_epoch"` if `expected_lesson_revision_epoch is None`; `LessonProvenance.__post_init__` rejects partial `merged_from_epochs` (`set(epochs) != merged_keys`); `merged_target_map` and `_collect_subject_targets` raise on any missing `(pid, prev)` in `merged_from_epochs`. `sp5-c-lesson-lifecycle-oracle.md` §1.2, §1.3, §2, §4, and §5 clarify the pre-deployment v1 boundary: legacy serialized payloads lacking `lesson_revision_epoch` / full `merged_from_epochs` or using pre-epoch `proof_digest` are intentionally incompatible and fail closed.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure epoch & provenance validation).
  2. Restore, rollback & migration: `fixed here` (post-restore `revision_epoch` mismatches across both direct approvals and multi-ancestor merges reject fail-closed).
  3. Old binaries / version fences: `fixed here` (pre-deployment v1 boundary explicitly documented in `sp5-c-lesson-lifecycle-oracle.md` §2 & §5 Lens #3: records serialized without `lesson_revision_epoch` / `merged_from_epochs` fail closed rather than silently defaulting to `0`).
  4. Every path to the same invariant: `fixed here` (`validate_approval_subject`, `LessonProvenance`, `merged_target_map`, and `_collect_subject_targets` reject missing or partial epochs uniformly).
  5. Concurrency, shutdown & cutoffs: `not applicable` (stateless domain checks).
  6. Authority, identity & scope: `fixed here` (direct and merged approvals are cryptographically bound via `lesson_revision_epoch` in `proof_digest()` and validated end-to-end).
  7. Fail closed at limits & unknown: `fixed here` (`expected_lesson_revision_epoch=None` returns `"rejected_missing_lesson_revision_epoch"`, partial `merged_from_epochs` raises `BrainError(INVALID_INPUT)`).
  8. What actually left & to whom: `holds` (outbound `OutboundEgressBatch` strips internal epochs while admission blocks stale epochs prior to egress).
  9. The world outside the daemon: `holds` (untrusted approval payloads missing or forging epoch fields are rejected).
  10. Evidence & oracles: `fixed here` (`test_r11_lesson_lifecycle_and_conflict_hardening` and updated `test_sp5_lesson_conflict_merge.py:1789` / `test_sp5_lesson_lifecycle.py:948` verify `validate_approval_subject(..., expected_lesson_revision_epoch=None)`, partial `merged_from_epochs`, distinct `proof_digest` across epochs, and `record_to_dict` preservation).
  11. The document agrees with itself: `fixed here` (`docs/design/sp5-c-lesson-lifecycle-oracle.md` updated consistently across §1.2, §1.3, §2, §4, and §5 Lens #2/#3/#6).

### 5. Codex R11-5 — Lock-Free Port Execution & Post-Source-Check Policy/Deadline Verification in Jev Engine

- **Invariant:** Synchronous outbound admission must never hold concurrency locks across external policy or accounting port calls, and must re-verify policy snapshot, model/price/cap immutability, and deadline expiration after the final source restriction check and after concurrency slot acquisition before network dispatch.
- **Sibling sweep:** Audited all outbound dispatch entry points in `src/superbrain/domain/selection/jev_policy.py`: `select`, `enqueue_select`, `dispatch_queued_select`, `send_allowlisted_request`, `_pre_send_stop_reason`, `_send_with_retry`, `_live_snap_stop`, `_policy_stop`, and `_dispatch_once`, plus `src/superbrain/adapters/jev/stub_transport.py`. All outbound paths funnel through `_send_with_retry`. Reordered `_send_with_retry` so: (1) `commit_budget_admission` and `_policy_stop` (`is_restricted`) always run completely outside `_concurrency_lock`, (2) `_concurrency_lock` protects only fast in-memory `self._in_flight` check/insert, and (3) `_live_snap_stop(post_snap, deadline_ns)` verifies non-`None`, `jev_enabled`, `snap == post_snap` (catching same-epoch cap/model/price edits and `restrict_ref`), and `clock.monotonic_ns() < deadline_ns` both immediately after `_policy_stop` finishes and immediately after `_concurrency_lock` slot acquisition. Existing `finally:` cleanup discards `_in_flight` slot and calls `cancel_unsent_reservation` if any check aborts.
- **Lens table:**
  1. Crash between durable steps: `holds` (unsent aborts always transition accounting reservation to terminal `cancelled_unsent` at `$0`).
  2. Restore, rollback & migration: `holds` (epoch bumps during `commit_budget_admission` or final `is_restricted` check abort cleanly with `POLICY_EPOCH_CHANGED`).
  3. Old binaries / version fences: `holds` (pinned model/price and snapshot equality remain enforced across post-restriction and post-slot checks).
  4. Every path to the same invariant: `fixed here` (`select`, `dispatch_queued_select`, retry attempts, and `send_allowlisted_request` all traverse `_send_with_retry` + `_live_snap_stop`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`_concurrency_lock` never spans port calls; `deadline_ns` expiration inside `commit_budget_admission` or `is_restricted` aborts cleanly with `DEADLINE_EXCEEDED`).
  6. Authority, identity & scope: `fixed here` (disabling JEV, bumping epoch, restricting a prior source ref, or tightening `monthly_cap_usd` at the same epoch during `is_restricted` aborts before dispatch).
  7. Fail closed at limits & unknown: `fixed here` (policy unavailability or snapshot drift returns `POLICY_UNAVAILABLE` / `POLICY_EPOCH_CHANGED` with 0 transport sends).
  8. What actually left & to whom: `fixed here` (0 transport sends observed on every mutated/expired path; `len(_in_flight) == 0`).
  9. The world outside the daemon: `holds` (external policy or accounting stores cannot induce TOCTOU egress leaks or deadlock completions under `_concurrency_lock`).
  10. Evidence & oracles: `fixed here` (`test_sp5_jev_policy.py` verifies lock-freedom via `acquire(blocking=False)` inside both port hooks plus all 5 post-`is_restricted` mutation/expiry variants, budget-deadline expiry, and positive twin).
  11. The document agrees with itself: `holds` (`docs/design/sp5-a-offline-eval-spec.md` fail-closed JEV policy & lock-free admission rules agree with implementation).

### 6. Codex R11-6 — Fail-Closed JSON Integer-Digit-Limit Handling in Manifest & Inventory Readers

- **Invariant:** Every JSON parser ingesting untrusted or integrity-critical data must convert interpreter decoder limit exceptions (syntax, recursion, and integer-digit-limit `ValueError`) into the caller's defined fail-closed failure mode.
- **Sibling sweep:** Audited every `json.loads` call across `src/superbrain/domain/catalog/` and `scripts/inventory_sp5_catalog.py`: only `extract_manifest_license_values` (`_license_evidence.py:235`, shared across scanner `_detect_skill_license` manifest checks and importer `reconcile_bundle_license_bytes`) and `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1489`) parse untrusted or inventory JSON. Added `ValueError` alongside `(json.JSONDecodeError, RecursionError)` in both `extract_manifest_license_values` (returns `(UNRECOGNIZED_LABEL,)`) and `load_verified_inventory_generation` (raises `BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt or truncated inventory report: ...")`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure JSON decode error boundary).
  2. Restore, rollback & migration: `holds` (valid O6 fixtures remain unaffected).
  3. Old binaries / version fences: `holds` (valid schema_version=1 artifacts load cleanly).
  4. Every path to the same invariant: `fixed here` (both manifest license extraction and verified inventory loading catch `ValueError` alongside `JSONDecodeError` and `RecursionError`).
  5. Concurrency, shutdown & cutoffs: `holds` (CPython default 4300-digit safeguard enforced cleanly).
  6. Authority, identity & scope: `holds` (oversized integer payloads cannot elevate manifest rights or bypass integrity checks).
  7. Fail closed at limits & unknown: `fixed here` (4301-digit integer in arbitrary JSON fields yields `(UNRECOGNIZED_LABEL,)` in manifest extraction and `BrainError(INTEGRITY_FAILURE)` with decoder error prefix in inventory loading).
  8. What actually left & to whom: `holds` (no change to outbound artifacts).
  9. The world outside the daemon: `fixed here` (handles adversarial JSON integers >4300 digits in untrusted skills or modified report files).
  10. Evidence & oracles: `fixed here` (`test_r11_catalog_license_json_and_path_hardening` asserts 4301-digit int in non-license field returns `(UNRECOGNIZED_LABEL,)` and raises `BrainError(INTEGRITY_FAILURE, "...corrupt or truncated inventory report...")`; existing depth-15000 test asserts `RecursionError` decoder branch cleanly).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §4 fail-closed report loading matches implementation).

### 7. Codex R11-7 — Host Path Scrubbing & Domain Boundary Rejection in Catalog Inventory Entries & Decisions

- **Invariant:** No local drive prefix, UNC share, user home directory, or file URI may enter portable inventory or decision records regardless of whether it originated from filesystem paths or untrusted metadata.
- **Sibling sweep:** Audited every producer and dataclass constructor in `src/superbrain/ports/catalog_import.py` (`_HOST_PATH_RE`, canonical `contains_host_path`, `ProvenanceRecord.__post_init__`), `src/superbrain/domain/catalog/_license_evidence.py` (re-exporting `contains_host_path`, `normalize_license_label`), `src/superbrain/domain/catalog/__init__.py` (`InventoryEntry.__post_init__` including all entry, license, and bundled-resource text fields; `DecisionNeededEntry.__post_init__` across all decision fields), and `scripts/inventory_sp5_catalog.py` (`_normalize_rel_for_portable_id`, `_sanitize_external_name`, `_build_entry`, `_build_decisions_report`, `scan_catalogs`). `_HOST_PATH_RE` enforces Windows drives (incl. embedded `local_skills:D:\...`), backslash and forward-slash UNC (`\\srv\share` & `//srv/share`), `file://`, and POSIX root prefixes even after `(`, `:`, `=`, quotes, or whitespace (`re.IGNORECASE`); `normalize_license_label` maps host paths to `UNRECOGNIZED_LABEL`; `_build_entry` enforces `contains_host_path` rejection on `norm_rel`, scrubs `skill_name` via `_sanitize_external_name`, and strips host paths from `version`; and domain/port `__post_init__` bounds enforce `BrainError` fail-closed.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure sanitization and validation).
  2. Restore, rollback & migration: `holds` (existing O6 inventory generation across 448 + 190 + 20 items passes full `__post_init__` checks with 0 diff).
  3. Old binaries / version fences: `holds` (verified reader re-validates every entry and rejects host-path payloads).
  4. Every path to the same invariant: `fixed here` (single canonical `contains_host_path` shared by `ProvenanceRecord`, scanner scrubbing, `_license_evidence.py`, and all text fields of `InventoryEntry`, `BundledResourceSpec`, and `DecisionNeededEntry`).
  5. Concurrency, shutdown & cutoffs: `not applicable` (constant-cost regex validation).
  6. Authority, identity & scope: `fixed here` (untrusted frontmatter `name:` / `version:` cannot inject host filesystem paths into portable catalog reports).
  7. Fail closed at limits & unknown: `fixed here` (direct constructor payloads with Windows `C:\`, UNC `\\`/`//`, POSIX `/home/` or `foo(/Users/alice)`, `local_skills:D:\...`, or `file://` raise `BrainError(UNSAFE_PATH)` / `BrainError(INVALID_INPUT)`).
  8. What actually left & to whom: `fixed here` (inventory and decisions JSON shared with SP6 never retain host usernames/paths).
  9. The world outside the daemon: `fixed here` (crafted `SKILL.md` frontmatter metadata is scrubbed cleanly while clean identifiers pass intact).
  10. Evidence & oracles: `fixed here` (`test_r11_catalog_license_json_and_path_hardening` tests Windows/POSIX frontmatter scrubbing, `subject_name` hygiene, clean twin, and direct `InventoryEntry`/`BundledResourceSpec`/`DecisionNeededEntry`/`ProvenanceRecord` rejections across all path variants).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §1 & §4 outbound/report hygiene invariants now hold uniformly across both filesystem IDs and metadata fields).

### 8. Codex R11-8 — Test Oracle Tightening & Fix-Note Precision

- **Invariant:** Every test oracle and fix note claiming closure must distinguish the guarded branch from upstream rejections by an exact error code or behavior and accurately cite only verified repository symbols, filenames, and section numbers.
- **Sibling sweep:** Audited all claims and assertions across `docs/reviews/2026-12-06-sp5-parallel-r10-fix-note.md`, `tests/domain/test_sp5_catalog_import.py`, and `tests/domain/test_sp5_lesson_lifecycle.py`. Replaced weak `in (("MIT",), (UNRECOGNIZED_LABEL,))` manifest assertion with exact `== (UNRECOGNIZED_LABEL,)` (verified CPython 3.14 depth trigger `15_000` nested JSON objects for `"corrupt or truncated inventory report"` rather than schema fallback); added explicit UTF-8 BOM, CRLF, trailing-space delimiter, empty frontmatter, and unclosed frontmatter assertions in `scan_catalogs`; added direct 2nd-proof UC digest failure test distinguishing `direct_uc_failures` across multi-proof lineages; separated `cur_pol` mid-loop mutation, `final_pol` post-loop mutation, and a true `revision_epoch`-only peer swap (identical `lesson_id`, `revision`, and `content_digest`, differing solely on `revision_epoch=2`, plus direct `peer_identity_key` inequality assertion) in `run_conflict_review`; and corrected all R9 §6 / `sp5-a-offline-eval-spec.md` / `_parent_confirmed_keys` / `write_inventory_reports` documentation references above.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (fix-note documentation cleanly distinguishes per-file `os.replace` swaps vs fail-closed mixed-generation load).
  2. Restore, rollback & migration: `holds` (verified offline without fixture mutation).
  3. Old binaries / version fences: `holds` (`revision_epoch`-only peer swap test confirms distinct epoch identity handling).
  4. Every path to the same invariant: `fixed here` (separately exercised `cur_pol` loop guard, `final_pol` post-loop guard, `direct_uc_failures`, and decoder `RecursionError`/`ValueError` branches).
  5. Concurrency, shutdown & cutoffs: `holds` (CPython 3.14 stack exhaustion behavior verified empirically).
  6. Authority, identity & scope: `fixed here` (BOM/CRLF/whitespace/empty/unclosed frontmatter and 2nd-proof digest mismatch verified directly).
  7. Fail closed at limits & unknown: `fixed here` (unclosed frontmatter fails closed as `UNKNOWN_FAIL_CLOSED`; deep object nesting triggers exact decoder `RecursionError` message).
  8. What actually left & to whom: `holds` (test-only and doc-only corrections).
  9. The world outside the daemon: `holds` (covers real-world UTF-8 BOM, CRLF, and adversarial JSON nesting inputs).
  10. Evidence & oracles: `fixed here` (every tightened assertion executes and passes in `pytest -q tests/domain/test_sp5_*.py`).
  11. The document agrees with itself: `fixed here` (top-of-note corrections align prior fix notes with exact repository filenames and section numbers).

### 9. Subagent R11-1 — Full Strict `mypy --no-incremental` Compliance Across `src`, `tests`, and `scripts`

- **Invariant:** Every Python module in the repository's configured type-checking scope (`files = ["src", "tests", "scripts"]` with `strict = true`) must pass `uv run --locked mypy --no-incremental` without unexamined subsets or suppressions masking errors.
- **Sibling sweep:** Ran un-scoped `uv run --locked mypy --no-incremental` across all `588` files matching `pyproject.toml` and `scripts/gate.py`. Eliminated all 5 errors across `tests/domain/test_sp5_jev_policy.py` (`_BlockingTransport` explicit `outcomes`/`clock` signature removing both `kwargs["clock"]` `object` assignment and unused `# type: ignore[arg-type]`; typed `_do_flip` / `_invoke_mut` helper functions replacing untyped default-arg lambdas) and `tests/domain/test_sp5_catalog_import.py` (`isinstance(..., dict)` narrowing for `summary`, round-trip `to_dict()` assertions on `loaded_ag`/`loaded_loc`/`loaded_dec`, and tuple equality `("MIT",)` / `("Apache-2.0",)` matching `extract_license_file_labels` return type). Zero mypy errors remain across all 588 files.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (static type checking).
  2. Restore, rollback & migration: `holds` (no runtime schema impact).
  3. Old binaries / version fences: `not applicable` (compile-time check).
  4. Every path to the same invariant: `fixed here` (`uv run --locked mypy --no-incremental` with no path arguments checks `src`, `tests`, and `scripts` identically to `scripts/gate.py`).
  5. Concurrency, shutdown & cutoffs: `not applicable` (static analysis).
  6. Authority, identity & scope: `holds` (strict typing preserves port/domain protocol contracts cleanly).
  7. Fail closed at limits & unknown: `holds` (removed unused `# type: ignore[arg-type]` and explicit `isinstance` narrowing ensures missing fields fail loudly).
  8. What actually left & to whom: `holds` (test typing fixes only).
  9. The world outside the daemon: `not applicable` (internal CI/gate verification).
  10. Evidence & oracles: `fixed here` (`uv run --locked mypy --no-incremental` exited `0`: `Success: no issues found in 588 source files`).
  11. The document agrees with itself: `holds` (matches `pyproject.toml` `files = ["src", "tests", "scripts"]`, `strict = true`).

### 10. Subagent R11-2 — Eliminating Tautological Reader Oracle in Catalog Inventory Test

- **Invariant:** Every test assertion verifying persisted artifact loading must compare decoded outputs against expected content or exact failure reasons rather than conditions satisfied by any non-negative sequence length.
- **Sibling sweep:** Audited all assertions across `tests/domain/test_sp5_*.py` for `>= 0` (`rg -n ">= 0" tests/domain -g "test_sp5_*.py"`): line `2472` (`assert len(load_verified_inventory_generation(out_dup)[0]["entries"]) >= 0`) was the sole `>= 0` assertion; replaced it with exact content verification comparing `loaded_ag["entries"]`, `loaded_loc["entries"]`, `loaded_dec["decisions"]`, and `len(loaded_digs) == 3` against `[e.to_dict() for e in ag_r10.entries]`, `rep_r10.entries`, and `dec_r10.decisions`.
- **Lens table:**
  1. Crash between durable steps: `holds` (verifies round-trip integrity after `write_inventory_reports`).
  2. Restore, rollback & migration: `holds` (verifies exact serialized representation on disk).
  3. Old binaries / version fences: `holds` (schema_version and exact digest map size checked).
  4. Every path to the same invariant: `fixed here` (all three generated JSON reports and the 3-entry digest map are asserted against expected structured dicts).
  5. Concurrency, shutdown & cutoffs: `not applicable` (single-threaded round-trip test check).
  6. Authority, identity & scope: `holds` (`decisions` and rights classifications verified identically after reload).
  7. Fail closed at limits & unknown: `holds` (duplicate-key, `RecursionError`, and 4301-digit `ValueError` checks sit immediately after round-trip verification).
  8. What actually left & to whom: `holds` (confirms exact SP6-consumable JSON dicts).
  9. The world outside the daemon: `holds` (detects silent truncation or entry omission on reload).
  10. Evidence & oracles: `fixed here` (replaces tautological `>= 0` with exact `to_dict()` equality across all 3 reports).
  11. The document agrees with itself: `holds` (aligns test coverage with `sp5-b-license-import-inventory.md` §4 verified generation contract).
