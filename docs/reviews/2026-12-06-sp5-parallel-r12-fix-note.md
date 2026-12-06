# SP5 Parallel Work — Round 12 Remediation Fix Note

- **Target Commit:** Round 13 remediation commit on `sp5_parallel_work` (following R12 `9285b0326d7add4d35d8632c60e4e080335b2d70`)
- **Review Inputs Closed:** Codex CLI R12 (`codex-sp5-review-r12.md`: `R12-1` P2, `R12-2`–`R12-6` P3) + Independent `research` subagent `e803bc86` R12b review (`Subagent R12b P3`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes `Invariant`, `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)
- **Prior Note & Citation Corrections (`Codex R12-6`):**
  1. Corrects `docs/reviews/2026-12-06-sp5-parallel-r11-fix-note.md:92` (`R11-3` Lens #11): dormant lesson reactivation requirements sit in **`docs/design/sp5-c-lesson-lifecycle-oracle.md` §2** (`:81`) and are reflected in **§5** (`:143`), rather than §1.2 and §4.
  2. Corrects `docs/reviews/2026-12-06-sp5-parallel-r11-fix-note.md:204` (`Subagent R11-2` Lens #4): at commit `9285b03`, `test_sp5_catalog_import.py:2481` checked `len(loaded_digs) == 3`; this Round 12 change strengthens `test_sp5_catalog_import.py` to assert `loaded_digs == expected_digs` against SHA-256 digests independently computed from the written JSON files (`digest_bytes(path.read_bytes())`).

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R12-1 | P2 | Restore single-leading-backslash Windows rooted path rejection (`\Users\...`, `\Windows\...`, `\ProgramData\...`, embedded `\users\`, bracketed paths, wider POSIX roots) in `_HOST_PATH_RE` and enforce `contains_host_path` on `ProvenanceRecord.source_category` | Fixed & tested |
| Subagent R12b P3 | P3 | Enforce `contains_host_path` directly in `BundledResourceSpec.__post_init__` and cover `InventoryEntry.missing_evidence_gaps` | Fixed & tested |
| Codex R12-2 | P3 | Use `scan_markdown_fences(...).stripped_body` for SPDX presence checks in `_detect_skill_license`, assert exact conflicting vs pure-restricted degraded Markdown outcomes & gaps/clauses, and distinguish fenced SPDX examples vs real unrecognized SPDX headers | Fixed & tested |
| Codex R12-3 | P3 | Remove `"Permission is hereby granted, free of charge"` from MIT benchmark so `_has_standalone_mit_line` is exercised cleanly on positive pure headers and negative blank-padded inputs | Fixed & tested |
| Codex R12-4 | P3 | Isolate post-slot `_live_snap_stop` guard via `_HookedInFlightSet` mutating policy/clock right on slot acquisition across `JEV_DISABLED`, `POLICY_EPOCH_CHANGED`, `DEADLINE_EXCEEDED`, plus positive twin | Fixed & tested |
| Codex R12-5 | P3 | Isolate `revision_epoch`-only `peer_identity_key` swap via same-cardinality in-place replacement (`live_peers[0] = sw_e2`); isolate BOM/CRLF/trailing-space frontmatter checks without `LICENSE` fallback and add direct `parse_frontmatter` / `split_yaml_frontmatter` empty/unclosed checks | Fixed & tested |
| Codex R12-6 | P3 | Correct `r11-fix-note.md` `sp5-c-lesson-lifecycle-oracle.md` §2/:81 + §5/:143 dormant citation and assert exact `loaded_digs == expected_digs` SHA-256 verification | Fixed & tested |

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

### 1. Codex R12-1 — Rooted Windows/POSIX Host-Path Pattern Coverage & Full `ProvenanceRecord` Guards

- **Invariant:** Every portable provenance and inventory boundary must reject host filesystem paths uniformly across all emitted fields without regressing on rooted single-backslash or non-home root prefixes.
- **Sibling sweep:** Audited `_HOST_PATH_RE` / `contains_host_path` (`src/superbrain/ports/catalog_import.py:122-135`), `ProvenanceRecord.__post_init__` (`catalog_import.py:321-334`), `BundledResourceSpec.__post_init__` (`catalog_import.py:373-391`), `SkillRef` / `ImportTargetScope` (`catalog_import.py`), `InventoryEntry` / `DecisionNeededEntry` (`src/superbrain/domain/catalog/__init__.py:76-135,177-215`), `_license_evidence.py::normalize_license_label`, and `scripts/inventory_sp5_catalog.py` (`_normalize_rel_for_portable_id`, `_sanitize_external_name`, `_build_entry`, `_build_decisions_report`). Expanded `_HOST_PATH_RE` to match `\users\` anywhere, single-leading-backslash Windows rooted roots (`\users`, `\windows`, `\programdata`, `\program files`, etc.), bracket-delimited forms (`[\Users\...]`, `[/etc/passwd]`), and standard POSIX system roots (`/usr`, `/bin`, `/sbin`, `/lib`, `/srv`, `/run`, `/private`, `/proc`, `/sys`, `/dev`) while keeping HTTP/HTTPS upstream URLs clean. Added `self.source_category` to `ProvenanceRecord.__post_init__`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure constructor and pattern validation).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs across 448 + 190 + 20 items reproduce with 0 byte diff).
  3. Old binaries / version fences: `holds` (`verify_inventory_generation` / `load_verified_inventory_generation` reject host-path entries).
  4. Every path to the same invariant: `fixed here` (single canonical `_HOST_PATH_RE` and `contains_host_path` cover all `ProvenanceRecord`, `InventoryEntry`, `DecisionNeededEntry`, and `BundledResourceSpec` text fields).
  5. Concurrency, shutdown & cutoffs: `not applicable` (bounded compiled regex match).
  6. Authority, identity & scope: `fixed here` (all three `ProvenanceRecord` identity/category/origin strings enforce `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (`\Users\alice\skill`, `[\Users\alice\skill]`, `[/etc/passwd]`, `/usr/local/bin/tool`, `foo\Users\bar`, and `source_category` host paths raise fail-closed).
  8. What actually left & to whom: `fixed here` (portable provenance, inventory, and decision structures exclude OS path leaks across Windows, UNC, POSIX, and `file://`).
  9. The world outside the daemon: `fixed here` (restores single-leading-backslash Windows path blocking alongside clean upstream `https://github.com/users/alice/repo` URLs).
  10. Evidence & oracles: `fixed here` (`test_sp5_catalog_import.py` verifies `\Users\alice\skill`, `[\Users\...]`, `foo\Users\bar`, `[/etc/passwd]`, `/usr/local/bin/tool` across all `ProvenanceRecord` fields plus URL positive twin).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §1 & §4 path-hygiene rules hold across every portable model).

### 2. Subagent R12b P3 — Direct `BundledResourceSpec` & `missing_evidence_gaps` Host-Path Defense

- **Invariant:** Standalone portable child dataclasses and supplementary gap tuples must enforce the same host-path prohibition at their own constructor boundary rather than relying solely on parent container checks or static conventions.
- **Sibling sweep:** Checked `BundledResourceSpec.__post_init__` (`src/superbrain/ports/catalog_import.py:373-391`), `ImportResourcePayload.__post_init__` (hashes raw bytes, delegates `rel_path` normalization), `LicenseInfo.__post_init__`, `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:76-135`), and `DecisionNeededEntry.__post_init__` (`__init__.py:177-215`). Added direct `contains_host_path` validation inside `BundledResourceSpec.__post_init__` across `(rel_path, license_info.spdx_or_label, *evidence_sources, *conflicts, *obligations)` and added `*self.missing_evidence_gaps` to `InventoryEntry.__post_init__` (matching `DecisionNeededEntry.__post_init__` checking `*self.gaps`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure frozen dataclass `__post_init__`).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs pass unchanged).
  3. Old binaries / version fences: `holds` (schema and enum validation preserved).
  4. Every path to the same invariant: `fixed here` (`BundledResourceSpec` rejects host paths standalone and `InventoryEntry` matches `DecisionNeededEntry` on gap tuples).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous construction check).
  6. Authority, identity & scope: `holds` (no change to right calculation).
  7. Fail closed at limits & unknown: `fixed here` (raises `BrainError(ErrorCode.INVALID_INPUT)` immediately on bad `BundledResourceSpec` or `missing_evidence_gaps`).
  8. What actually left & to whom: `fixed here` (bundled metadata or gap lists cannot carry host paths).
  9. The world outside the daemon: `holds` (blocks direct untrusted payload construction).
  10. Evidence & oracles: `fixed here` (`test_sp5_catalog_import.py::_assert_host_paths_rejected` tests standalone `BundledResourceSpec` and `InventoryEntry(..., missing_evidence_gaps=(bp,))`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3 & §4 match).

### 3. Codex R12-2 — Stripped Body SPDX Check & Exact Degraded Markdown Scanner Oracles

- **Invariant:** Scanner classification and tests for degraded Markdown must ignore valid fenced SPDX examples during header presence checks and assert exact status, rights, clauses, conflicts, and gap sets rather than broad inequalities.
- **Sibling sweep:** Audited `scripts/inventory_sp5_catalog.py::_detect_skill_license` (`:222-238`), `_classify_bundled_resource_license` (`:643-670`), `_resolve_resource_label_set`, and `src/superbrain/domain/catalog/_license_evidence.py` (`extract_spdx_headers`, `extract_markdown_body_restricted_labels`). Updated `_detect_skill_license` to inspect `scan_markdown_fences(skill_md_text, strip_frontmatter=True).stripped_body.casefold()` instead of raw `skill_md_text.casefold()` so fenced `SPDX-License-Identifier:` examples inside valid code blocks do not preserve spurious `unrecognized_license_file_text` gaps when a restricted degraded clause exists. `_classify_bundled_resource_license` already prioritizes restricted terms ahead of unknown gaps via `_resolve_resource_label_set`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure classification).
  2. Restore, rollback & migration: `holds` (O6 fixture generation unchanged, `0` byte diff).
  3. Old binaries / version fences: `not applicable` (pure inspection).
  4. Every path to the same invariant: `fixed here` (`SKILL.md` scanner uses stripped CommonMark body matching `extract_markdown_body_restricted_labels`, and `_classify_bundled_resource_license` already isolates restricted tokens).
  5. Concurrency, shutdown & cutoffs: `holds` (single `scan_markdown_fences` pass).
  6. Authority, identity & scope: `fixed here` (fenced `SPDX-License-Identifier:` examples never leak misleading unrecognized-SPDX gaps alongside restricted terms).
  7. Fail closed at limits & unknown: `fixed here` (unfenced `CustomBad` SPDX preserves `unrecognized_license_file_text`, pure degraded restricted classifies `RESTRICTED`, and MIT-plus-restricted classifies `CONFLICTING` / `UNKNOWN_FAIL_CLOSED`).
  8. What actually left & to whom: `holds` (all restricted and conflicting items keep `sp6_public_export_eligible=False`).
  9. The world outside the daemon: `holds` (resists mixed fenced/unbounded Markdown documents).
  10. Evidence & oracles: `fixed here` (`test_sp5_catalog_import.py` adds pure-restricted twins, `"fenced-spdx-deep-prop"`, `"real-bad-spdx-deep-prop"`, and exact conflict/gap/right assertions).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 agrees).

### 4. Codex R12-3 — Non-Short-Circuiting Linear-Time Standalone MIT Benchmark

- **Invariant:** Complexity-regression benchmarks for an alternative branch of an extractor must construct inputs that cannot be satisfied by earlier short-circuit branches.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_license_evidence.py::extract_license_file_labels` (`:373-380`) and all callers/tests in `tests/domain/test_sp5_catalog_import.py`. Removed `"Permission is hereby granted, free of charge"` and standalone `"MIT\n"` from the benchmark input so only `_has_standalone_mit_line(folded)` matches `"The MIT License (MIT)\n"`, paired with a negative `"No license granted here.\n"` 20k-vs-100k timing check returning `()`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (unit benchmark).
  2. Restore, rollback & migration: `holds` (production matcher unchanged).
  3. Old binaries / version fences: `not applicable` (test oracle only).
  4. Every path to the same invariant: `fixed here` (positive and negative benchmarks exercise `_has_standalone_mit_line` directly without `"permission is hereby granted..."` short-circuiting).
  5. Concurrency, shutdown & cutoffs: `fixed here` (both positive and negative 100k-line inputs complete linearly in `< max(0.5, dt_20 * 12.0)`).
  6. Authority, identity & scope: `holds` (pure MIT header returns `("MIT",)`; non-license input returns `()`).
  7. Fail closed at limits & unknown: `holds` (negative 100k-line case returns `()`).
  8. What actually left & to whom: `holds` (test-only).
  9. The world outside the daemon: `holds` (detects quadratic backtracking if `_STANDALONE_MIT_RE` were ever reintroduced).
  10. Evidence & oracles: `fixed here` (`test_sp5_catalog_import.py` directly exercises both positive and negative `_has_standalone_mit_line` timing paths).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 O(N) guarantees accurately backed).

### 5. Codex R12-4 — Post-Slot `JevSelectionPolicyEngine` Snapshot & Deadline Oracle Isolation

- **Invariant:** Every post-admission re-verification barrier around lock release and external dispatch must be exercised by mutations injected strictly after earlier barriers have already passed.
- **Sibling sweep:** Audited `src/superbrain/domain/selection/jev_policy.py::_send_with_retry` (`:269-340`), `_live_snap_stop` (`:219-227`), and all tests in `tests/domain/test_sp5_jev_policy.py`. Pre-existing R11-5 hooks mutated during `commit_budget_admission` or `is_restricted` (prior to slot acquisition), leaving line `:332` un-isolated. Added `_HookedInFlightSet(set[str])` (`test_sp5_jev_policy.py:2021-2085`) firing right on `self._in_flight.add(inv_id)` (after pre-slot `_live_snap_stop` passes) across `JEV_DISABLED`, `POLICY_EPOCH_CHANGED`, and `DEADLINE_EXCEEDED`, plus a clean no-op positive twin.
- **Lens table:**
  1. Crash between durable steps: `holds` (aborted post-slot calls clean `_in_flight` via `finally` and settle as `cancelled_unsent` at `$0`).
  2. Restore, rollback & migration: `fixed here` (`POLICY_EPOCH_CHANGED` injected at slot acquisition aborts before dispatch).
  3. Old binaries / version fences: `holds` (snapshot immutability enforced post-slot).
  4. Every path to the same invariant: `fixed here` (covers `JEV_DISABLED`, `POLICY_EPOCH_CHANGED`, and `DEADLINE_EXCEEDED` specifically at the post-slot boundary).
  5. Concurrency, shutdown & cutoffs: `fixed here` (mutations during slot acquisition release `_in_flight` cleanly with 0 transport calls).
  6. Authority, identity & scope: `fixed here` (removing `_live_snap_stop` after slot acquisition now fails `_HookedInFlightSet` assertions immediately).
  7. Fail closed at limits & unknown: `fixed here` (all 3 failure modes cancel reservation and return stop reason).
  8. What actually left & to whom: `fixed here` (`len(tr_ps.calls) == 0` verified across all 3 failure paths; positive twin dispatches `1` call).
  9. The world outside the daemon: `holds` (models race between lock acquisition and policy/clock advance).
  10. Evidence & oracles: `fixed here` (`test_sp5_jev_policy.py` isolates post-slot `_live_snap_stop` independently of `commit_budget_admission` and `is_restricted`).
  11. The document agrees with itself: `holds` (`sp5-a-offline-eval-spec.md` matches).

### 6. Codex R12-5 — Same-Cardinality Epoch Peer Swap & Non-Fallback Frontmatter Oracles

- **Invariant:** Differential tests claiming sensitivity to a field change or header variant must eliminate secondary deltas (cardinality changes, fallback license files, or folder-name fallbacks) that would mask parser or comparator regressions.
- **Sibling sweep:** Audited `tests/domain/test_sp5_lesson_lifecycle.py` (`:1217-1241`), `tests/domain/test_sp5_catalog_import.py` (`:2582-2590`, `:2723-2745`), `src/superbrain/domain/lessons/conflict_and_merge.py::run_conflict_review`, `src/superbrain/domain/lessons/_egress_utils.py::peer_identity_key`, and `src/superbrain/domain/catalog/_markdown_fence.py::split_yaml_frontmatter`. In `test_sp5_lesson_lifecycle.py`, replaced `live_peers.append(sw_e2)` with `live_peers[0] = sw_e2` (keeping `len(live_peers) == 1` and identical `(lesson_id, revision, content_digest)`). In `test_sp5_catalog_import.py`, removed `LICENSE` files from `edge-bom`, `edge-crlf`, and `edge-spaces`, gave unique frontmatter-only `name:` (`fm-bom-only`, `fm-crlf-only`, `fm-spaces-only`) and `version:` (`2.0.1`, `2.0.2`, `2.0.3`), gave `edge-unclosed` a distinct ignored `name: fm-unclosed-ignored`, and added direct `parse_frontmatter` / `split_yaml_frontmatter` assertions on empty and unclosed headers.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test oracle isolation).
  2. Restore, rollback & migration: `fixed here` (replacing index `[0]` with `revision_epoch=2` forces `peer_identity_key` epoch comparison to detect the restored/swapped peer).
  3. Old binaries / version fences: `holds` (frontmatter delimiter variants match parser spec without legacy fallbacks).
  4. Every path to the same invariant: `fixed here` (all 5 frontmatter variants — BOM, CRLF, trailing spaces, empty, unclosed — are isolated against fallback directory/LICENSE masking).
  5. Concurrency, shutdown & cutoffs: `holds` (`run_conflict_review` detects in-place peer swap before activation).
  6. Authority, identity & scope: `fixed here` (removing `revision_epoch` from `peer_identity_key` now lets `live_peers[0] = sw_e2` pass through to `ACTIVE`, failing the test).
  7. Fail closed at limits & unknown: `fixed here` (unclosed `---` ignores frontmatter metadata and leaves license `UNKNOWN_FAIL_CLOSED`).
  8. What actually left & to whom: `holds` (no production change).
  9. The world outside the daemon: `holds` (covers real-world BOM/CRLF/whitespace `SKILL.md` frontmatter inputs).
  10. Evidence & oracles: `fixed here` (`test_sp5_lesson_lifecycle.py:1217-1241` and `test_sp5_catalog_import.py:2582-2590,2723-2745`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 & `sp5-c-lesson-lifecycle-oracle.md` match).

### 7. Codex R12-6 — Fix-Note Section Precision & Verified SHA-256 Digest Comparison

- **Invariant:** Documentation cross-references and oracle summaries must cite exact section numbers containing the rule and describe only assertions actually executed against computed values.
- **Sibling sweep:** Audited `docs/reviews/2026-12-06-sp5-parallel-r11-fix-note.md` (`:92`, `:204`, Summary Table), `docs/design/sp5-c-lesson-lifecycle-oracle.md` (`§2 :81`, `§5 :143`), and `tests/domain/test_sp5_catalog_import.py` (`:2483-2491`). Strengthened `test_sp5_catalog_import.py` to compute expected SHA-256 digests directly (`digest_bytes((out_dup / fn).read_bytes())`) and assert `loaded_digs == expected_digs`, and recorded the exact `sp5-c-lesson-lifecycle-oracle.md` §2 `:81` + §5 `:143` dormant citation correction in the top section of this fix note.
- **Lens table:**
  1. Crash between durable steps: `holds` (SHA-256 integrity map verified across all 3 artifact files).
  2. Restore, rollback & migration: `holds` (verifies exact byte-digest binding on reload).
  3. Old binaries / version fences: `holds` (v1 boundary citations checked against `sp5-c-lesson-lifecycle-oracle.md`).
  4. Every path to the same invariant: `fixed here` (all 3 report contents and all 3 SHA-256 file digests verified against expected values).
  5. Concurrency, shutdown & cutoffs: `not applicable` (test oracle & documentation accuracy).
  6. Authority, identity & scope: `holds` (`source_report_digests` validated by value, not merely length).
  7. Fail closed at limits & unknown: `holds` (mismatched digest values would fail `loaded_digs == expected_digs`).
  8. What actually left & to whom: `holds` (exact verified digest verification).
  9. The world outside the daemon: `holds` (guards against silent digest substitution keeping map length `3`).
  10. Evidence & oracles: `fixed here` (`test_sp5_catalog_import.py` asserts `loaded_digs == expected_digs` with exact file SHA-256 values).
  11. The document agrees with itself: `fixed here` (corrections above align `r11-fix-note.md` citations with `sp5-c-lesson-lifecycle-oracle.md` §2 `:81` & §5 `:143` and exact digest oracle).
