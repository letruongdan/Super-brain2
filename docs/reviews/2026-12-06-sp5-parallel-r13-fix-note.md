# SP5 Parallel Work — Round 13 Remediation Fix Note

- **Target Commit:** Round 14 remediation commit on `sp5_parallel_work` (following R13 `b3e765d2f65c1005d2748d43e75f0f6452d59079`)
- **Review Inputs Closed:** Codex CLI R13 (`codex-sp5-review-r13.md`: `R13-1` P2, `R13-2`–`R13-4` P3) + Independent `research` subagent `91d5f282` R13 review (`Subagent R13 P3`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R13-1 | P2 | Replace allowlist prefix matching in `contains_host_path` with syntax-based URL-stripping (`_HTTP_URL_RE`) + OS path/UNC/rooted matching (`_HOST_PATH_RE`), add iterative `has_host_path_in_json` guards on `CatalogInventoryReport`/`DecisionsNeededReport` & `load_verified_inventory_generation`, and test serialize/reload round-trips | Fixed & tested |
| Codex R13-2 | P3 | Lock exact `status`, `spdx_or_label`, `evidence_sources`, `conflicts`, both `internal_import_right` & `redistribution_right`, and exact `missing_evidence_gaps` across all degraded Markdown, fenced/unfenced SPDX, and restricted-asset fixtures | Fixed & tested |
| Codex R13-3 | P3 | Isolate every `BundledResourceSpec` license field (`spdx_or_label`, `evidence_sources`, `conflicts`, `obligations`), isolate `rel_path` (`contains_host_path` after `normalize_bundle_rel_path`), and cover report-level `CatalogInventoryReport` / `DecisionsNeededReport` guards | Fixed & tested |
| Codex R13-4 | P3 | Add direct `split_yaml_frontmatter` assertions separating closed empty frontmatter (`("", body)`) from plain body (`(None, body)`) and unclosed delimiters | Fixed & tested |
| Subagent R13 P3 | P3 | Record verified line-range corrections for `docs/reviews/2026-12-06-sp5-parallel-r12-fix-note.md` (`:76`, `:110`, `:127`, `:138`) at commit `b3e765d` and current HEAD | Documented |

---

## Verification Gate Summary (Post-Final Edit)

- `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
- `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 588 source files`)
- `uv run --locked lint-imports` -> **EXIT 0** (`Analyzed 293 files, 1942 dependencies`, `Contracts: 2 kept, 0 broken`)
- `uv run --locked pytest -q` across all 5 SP5 suites (`test_sp5_catalog_import.py`, `test_sp5_jev_policy.py`, `test_sp5_lesson_conflict_merge.py`, `test_sp5_lesson_lifecycle.py`, `test_sp5_offline_eval.py`) -> **EXIT 0** (`99 passed in 8.36s`)
- `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` -> **EXIT 0** (`740 passed, 12 skipped in 119.80s`)
- O6 fixture determinism (`scripts/inventory_sp5_catalog.py --generated-at "2026-12-06T07:42:00Z"`) -> **EXIT 0** (`O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False`, `OVER_600=[]`)
- Line-count budget: `OVER_600=[]` (`src/superbrain/ports/catalog_import.py` = `598` lines, `src/superbrain/domain/catalog/__init__.py` = `339` lines).

---

## Detailed 3-Part Fix Notes

### 1. Codex R13-1 — Syntax-Based Host-Path Detection & Report Metadata Sibling Guards

- **Invariant:** Every portable metadata boundary and persisted report verification step must reject OS paths, UNC shares, and local file URIs by path syntax while preserving valid HTTP/HTTPS URLs under one shared rule.
- **Sibling sweep:** Audited every boundary calling `contains_host_path` and every portable structure emitting serialized metadata:
  - `_HTTP_URL_RE`, `_HOST_PATH_RE`, `contains_host_path` (`src/superbrain/ports/catalog_import.py:122-132`): strips well-formed HTTP/HTTPS URLs (alphanumeric host start, no backslashes or enclosing brackets/quotes) via `_HTTP_URL_RE.sub(" ", value)` before scanning for Windows drive prefixes (`[A-Za-z]:[/\\]`), `file://`, remaining `//` (catching UNC shares while ignoring stripped HTTP/HTTPS URLs), backslash paths (`\\[^\s<>\"'`()\[\]{}]`, catching spaces in paths and mixed separators like `\a/b`), and rooted POSIX segments (`(?<![A-Za-z0-9_.+%-])/[A-Za-z0-9_.-]+`, catching arbitrary root directories and bracketed/quoted/backtick/tag-delimited roots without breaking license slashes like `Apache-2.0 / MIT`, `GPL-3.0+/MIT`, or relative bundle paths like `references/guide.md`).
  - `ProvenanceRecord.__post_init__` (`src/superbrain/ports/catalog_import.py:321-334`) and `BundledResourceSpec.__post_init__` (`src/superbrain/ports/catalog_import.py:373-389`): already enforce `contains_host_path`; `SkillRef` and `ImportTargetScope` enforce opaque identifier syntax (`require_opaque_id`).
  - `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:94-150`) and `DecisionNeededEntry.__post_init__` (`__init__.py:195-234`): already enforce `contains_host_path` across all metadata, license, bundled-resource, and gap fields.
  - Added iterative `has_host_path_in_json` (`src/superbrain/domain/catalog/__init__.py:53-68`, explicit stack so deeply nested JSON cannot trigger Python `RecursionError`), wired it into `CatalogInventoryReport.__post_init__` (`__init__.py:280-281`) and `DecisionsNeededReport.__post_init__` (`__init__.py:315-316`), and added `scan_metadata` dict + `has_host_path_in_json` verification on reload inside `scripts/inventory_sp5_catalog.py::load_verified_inventory_generation` (`:1503-1506`; `entries`, `summary`, and `decisions` are already re-validated on reload via `InventoryEntry`/`BundledResourceSpec`/`DecisionNeededEntry` constructors and recomputed equality).
  - Checked `scripts/inventory_sp5_catalog.py` (`_sanitize_external_name` `:690-696`, `_build_entry` `:699-720`), `src/superbrain/domain/catalog/_license_evidence.py::normalize_license_label` (`:246-254`), and all 3 committed O6 fixtures (`448 / 190 / 20`): 0 false positives (`O6_DIFF_BYTES=0`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure input validation and atomic reload verification).
  2. Restore, rollback & migration: `holds` (O6 JSON fixtures reproduce identically with `O6_DIFF_BYTES=0`).
  3. Old binaries / version fences: `holds` (`load_verified_inventory_generation` rejects unsafe/malformed `scan_metadata` alongside tampered entries).
  4. Every path to the same invariant: `fixed here` (all callers converge on one syntax-based `contains_host_path`, plus iterative `has_host_path_in_json` covering top-level report `scan_metadata` and `summary`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (explicit stack traversal in `has_host_path_in_json` avoids recursion overflow on nested JSON payloads).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` identity/category/origin continue enforcing `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (arbitrary OS/UNC/POSIX syntax forms fail closed without relying on prefix allowlists; nested report metadata uses bounded iterative traversal).
  8. What actually left & to whom: `fixed here` (neither `ProvenanceRecord.to_dict()` nor persisted JSON inventory/decision reports can serialize or reload host filesystem paths).
  9. The world outside the daemon: `fixed here` (syntax-based matcher blocks unenumerated host mount/workspace paths while preserving upstream `https://...` URLs containing `//` or `/users/`).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2694-2838` tests direct `contains_host_path`, `ProvenanceRecord` `to_dict()`/`from_dict()`, `CatalogInventoryReport`/`DecisionsNeededReport` guards, and `write_inventory_reports` -> `load_verified_inventory_generation` positive/tampered reload round-trips).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §1 & §4 path-hygiene rules hold without contradicting valid URL provenance).

### 2. Codex R13-2 — Exact Degraded Markdown & Mixed-Evidence Test Oracles

- **Invariant:** Test oracles verifying license and rights classification must assert exact status, rights, evidence sources, conflicts, and evidence gaps so unexpected or missing findings cannot pass silently.
- **Sibling sweep:** Audited all scanner classification assertions in `tests/domain/test_sp5_catalog_import.py:2604-2658`, `_detect_skill_license` (`scripts/inventory_sp5_catalog.py:175-242`), and `_classify_bundled_resource_license` (`:539-687`). Tightened assertions on `tilde-gpl`, `tilde-arr`, `deep-prop`, `tilde-gpl-pure`, `tilde-arr-pure`, `deep-prop-pure`, `fenced-spdx-deep-prop`, `real-bad-spdx-deep-prop`, and `asset-tilde-gpl` to assert exact equality (`==` / `is`) on `skill_license.status`, `skill_license.spdx_or_label`, `skill_license.evidence_sources`, `skill_license.conflicts`, BOTH `internal_import_right` and `redistribution_right`, and `missing_evidence_gaps`. Notice `tilde-gpl`/`tilde-arr`/`deep-prop` have both `LICENSE` (MIT) and `license: MIT` frontmatter alongside the Markdown clause, so their exact conflict tuple is `("license_file:LICENSE:MIT", "skill_frontmatter:MIT", f"skill_md_clause:{exp_rest}")` while pure/fenced/real-bad cases lock their exact non-empty/empty tuples.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test oracle tightening only).
  2. Restore, rollback & migration: `holds` (no change to production classifier or O6 fixtures).
  3. Old binaries / version fences: `not applicable` (test-only assertions).
  4. Every path to the same invariant: `fixed here` (all degraded Markdown, fenced-SPDX, unfenced-SPDX, pure-restricted, conflicting, and bundled-asset fixtures lock complete tuples).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous scanner test).
  6. Authority, identity & scope: `fixed here` (locks both `internal_import_right` and `redistribution_right` across every fixture).
  7. Fail closed at limits & unknown: `fixed here` (`real-bad-spdx-deep-prop` locks exact dual gap tuple `("unrecognized_license_file_text", "skill_license_conflict")` and `UNKNOWN_FAIL_CLOSED` rights while `fenced-spdx-deep-prop` locks exact pure `("restricted_or_proprietary_license",)`).
  8. What actually left & to whom: `holds` (`asset-tilde-gpl` locks `sp6_public_export_eligible is False` and restricted rights).
  9. The world outside the daemon: `holds` (validates untrusted Markdown fixture mixes cleanly).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2604-2658` eliminates loose membership/exclusion checks that could mask extra conflicts or gaps).
  11. The document agrees with itself: `holds` (oracle matches observed scanner behavior and `sp5-b-license-import-inventory.md` §3.1).

### 3. Codex R13-3 — Single-Field Guard Isolation for Bundled Resources & Reports

- **Invariant:** Negative constructor tests covering multi-field validation invariants must isolate each guarded subfield on an otherwise valid object so removing any single subfield check causes the test to fail.
- **Sibling sweep:** Audited `_assert_host_paths_rejected` (`tests/domain/test_sp5_catalog_import.py:2698-2742`), `BundledResourceSpec.__post_init__` (`src/superbrain/ports/catalog_import.py:373-389`), `normalize_bundle_rel_path` (`catalog_import.py:170-176`), `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:94-150`), `DecisionNeededEntry.__post_init__` (`__init__.py:195-234`), `CatalogInventoryReport.__post_init__` (`__init__.py:267-283`), and `DecisionsNeededReport.__post_init__` (`__init__.py:306-317`). Replaced the multi-field `LicenseInfo(bp, ..., (bp,))` test inside `_assert_host_paths_rejected` with 4 separate single-field assertions (`spdx_or_label`, `evidence_sources`, `conflicts`, `obligations`), added report-level isolation assertions on `CatalogInventoryReport` (`scan_metadata`, `summary`) and `DecisionsNeededReport` (`summary`), and added an explicit `rel_path` isolation test using `"foo(/Users/alice)/guide.md"` (first asserting `normalize_bundle_rel_path` accepts it, then asserting `BundledResourceSpec` raises `ErrorCode.INVALID_INPUT` with `"host path prohibited in bundled resource metadata"`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (unit constructor oracle).
  2. Restore, rollback & migration: `holds` (production guards preserved and extended cleanly to report objects).
  3. Old binaries / version fences: `not applicable` (unit constructor oracle).
  4. Every path to the same invariant: `fixed here` (each individual field of `BundledResourceSpec`, `InventoryEntry`, `DecisionNeededEntry`, `ProvenanceRecord`, `CatalogInventoryReport`, and `DecisionsNeededReport` is mutated in isolation).
  5. Concurrency, shutdown & cutoffs: `not applicable` (pure synchronous constructor validation).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` tests already isolate all 3 fields individually).
  7. Fail closed at limits & unknown: `fixed here` (removing any single field from `BundledResourceSpec.__post_init__`, including `rel_path` or `obligations` or `conflicts`, now causes test failure).
  8. What actually left & to whom: `holds` (no change to outbound payload contracts).
  9. The world outside the daemon: `fixed here` (`foo(/Users/alice)/guide.md` proves `contains_host_path` catches relative-path embeddings that pass `normalize_bundle_rel_path`).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2698-2742`).
  11. The document agrees with itself: `holds` (matches `sp5-b-license-import-inventory.md` §1 & §3).

### 4. Codex R13-4 — Direct Splitter Oracle for Closed Empty Frontmatter vs Plain Body

- **Invariant:** Frontmatter parser tests must directly inspect both components of the splitter return tuple so closed empty delimiters cannot be conflated with unprefixed Markdown bodies.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_markdown_fence.py::split_yaml_frontmatter` (`:50-60`), `scan_markdown_fences` (`:63-86`), `src/superbrain/domain/catalog/_license_evidence.py::parse_frontmatter`, and `tests/domain/test_sp5_catalog_import.py:2840-2863` (fixture setup `:2588-2597`). Added direct assertions verifying `split_yaml_frontmatter("---\n---\nBody\n") == ("", "Body\n")`, `split_yaml_frontmatter("---\n---\n") == ("", "")`, `split_yaml_frontmatter("Body\n") == (None, "Body\n")`, alongside unclosed `split_yaml_frontmatter("---\nname: fm-unclosed\nlicense: MIT\n") == (None, ...)`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure parser unit test).
  2. Restore, rollback & migration: `holds` (production parser unchanged).
  3. Old binaries / version fences: `not applicable` (unit oracle only).
  4. Every path to the same invariant: `fixed here` (tests both `parse_frontmatter` and underlying `split_yaml_frontmatter` across closed-empty+body, closed-empty-only, plain body, and unclosed header).
  5. Concurrency, shutdown & cutoffs: `not applicable` (pure synchronous parser).
  6. Authority, identity & scope: `holds` (`edge-empty` and `edge-unclosed` still classify as `UNKNOWN_FAIL_CLOSED`).
  7. Fail closed at limits & unknown: `fixed here` (verifies `split_yaml_frontmatter` strips closed empty headers while returning `None` on unclosed or absent headers).
  8. What actually left & to whom: `holds` (test-only).
  9. The world outside the daemon: `holds` (handles real-world Markdown skills starting with empty `---\n---\n` blocks or plain text).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2855-2863`).
  11. The document agrees with itself: `holds` (matches `sp5-b-license-import-inventory.md` §3.1).

### 5. Subagent R13 P3 — Verified Line-Range Erratum for `r12-fix-note.md`

- **Invariant:** Fix-note citations referencing implementation and test spans must match the exact line numbers present in the referenced commit and remain accurately tracked after subsequent edits.
- **Sibling sweep:** Re-verified every line citation in `docs/reviews/2026-12-06-sp5-parallel-r12-fix-note.md` (`:76`, `:110`, `:127`, `:138`) against both commit `b3e765d` (`git show b3e765d`) and the current working tree, plus `test_sp5_lesson_lifecycle.py:1217-1241` (confirmed exact):
  1. `r12-fix-note.md:110` cited `src/superbrain/domain/selection/jev_policy.py::_send_with_retry` as `:269-340`; exact span at both `b3e765d` and current HEAD is **`:279-362`**.
  2. `r12-fix-note.md:76` cited `scripts/inventory_sp5_catalog.py::_classify_bundled_resource_license` Markdown branch as `:643-670`; exact span at `b3e765d` was function **`:538-686`** / Markdown branch **`:645-673`** (now **`:539-687`** / **`:646-674`** at current HEAD after adding `has_host_path_in_json` at `:44`).
  3. `r12-fix-note.md:127,138` cited `tests/domain/test_sp5_catalog_import.py` R11-8/R12-5 spans as `:2582-2590, :2723-2745`; exact spans at `b3e765d` were **`:2582-2591`** & **`:2723-2743`** (now **`:2588-2597`** & **`:2840-2863`** at current HEAD).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (documentation accuracy erratum).
  2. Restore, rollback & migration: `holds` (no runtime change).
  3. Old binaries / version fences: `not applicable` (documentation review record).
  4. Every path to the same invariant: `fixed here` (all `jev_policy.py`, `scripts/inventory_sp5_catalog.py`, `test_sp5_catalog_import.py`, and `test_sp5_lesson_lifecycle.py` spans in `r12-fix-note.md` checked against `b3e765d` and HEAD).
  5. Concurrency, shutdown & cutoffs: `not applicable` (documentation record).
  6. Authority, identity & scope: `not applicable` (documentation record).
  7. Fail closed at limits & unknown: `not applicable` (documentation record).
  8. What actually left & to whom: `not applicable` (documentation record).
  9. The world outside the daemon: `not applicable` (documentation record).
  10. Evidence & oracles: `fixed here` (line ranges verified directly via `git show b3e765d` and `read_file`/`rg -n`).
  11. The document agrees with itself: `fixed here` (erratum reconciles `r12-fix-note.md` prose spans without altering immutable historical history, and all spans in this R13 fix note are verified at current HEAD).
