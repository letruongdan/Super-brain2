# SP5 Parallel Work — Round 15 Remediation Fix Note

- **Target Commit:** Round 16 remediation commit on `sp5_parallel_work` (following R15 `8ae33d537b0844b0fbc8fbde7172fe85e3c6dfa7`)
- **Review Inputs Closed:** Codex CLI R15 (`codex-sp5-review-r15.md`: `R15-1` P2, `R15-2` P2, `R15-3`–`R15-6` P3) + Independent `research` subagent `1c09cd4b` R15 review (`Finding 1` P2, `Finding 2` P3, `Finding 3` P3)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R15-1 + Subagent Finding 2 | P2 / P3 | Replace regex heuristics in `contains_host_path` with a single-pass `O(N)` URL/path parser module (`src/superbrain/ports/_host_path.py`) handling nested URL parens, `userinfo@`, trailing FQDN dots, IPv6/ports, Unicode `İ` indices, bare `/`, delimited 1-segment space roots, and `=` / `)` concatenations | Fixed & tested |
| Codex R15-2 + Subagent Finding 1 | P2 | Eliminate quadratic backtracking via single-pass linear parser (`_strip_http_urls` + `contains_host_path`), add 20k-vs-100k benchmarks, and bound report reads with `MAX_INVENTORY_REPORT_BYTES = 32 * 1024 * 1024` before reading under `_inventory_publish_lock` | Fixed & tested |
| Codex R15-3 | P3 | Implement complementary `_FrozenJsonList.__ne__` alongside `__eq__` and test `==` / `!=` symmetrically across operand orders and `replace()` | Fixed & tested |
| Codex R15-4 | P3 | Reject non-standard JSON constants (`NaN`, `Infinity`, `-Infinity`) via `parse_constant` in `load_verified_inventory_generation` and `extract_manifest_license_values`, plus `validate_json(scan_meta)` on reload | Fixed & tested |
| Codex R15-5 | P3 | Isolate `_serialize_report_bytes` via `_StubReport` test double (`INTEGRITY_FAILURE`) + positive twin and assert exact full diagnostic strings (including filename) on reload tamper cases | Fixed & tested |
| Codex R15-6 + Subagent Finding 3 | P3 | Assert `obligations == ()` across sibling fixtures, `len(asset_e.bundled_resources) == 2`, `fenced-clean.bundled_resources` `LicenseInfo`, accurate positive-twin descriptions, and `r14-fix-note.md` span erratum | Fixed & documented |

---

## Verification Gate Summary (Post-Final Edit)

- **Receipt:** Recorded verbatim with pre-commit SHA `8ae33d537b0844b0fbc8fbde7172fe85e3c6dfa7`, OS (`Windows-11-10.0.26300-SP0`), and Python (`3.14.3`) in `r16-gate-receipt.txt`.
- `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
- `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 589 source files`)
- `uv run --locked lint-imports` -> **EXIT 0** (`Analyzed 294 files, 1943 dependencies`, `Contracts: 2 kept, 0 broken`)
- `uv run --locked pytest -q` across all 5 SP5 suites -> **EXIT 0** (`99 passed in 10.91s`)
- `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` -> **EXIT 0** (`740 passed, 12 skipped in 120.47s`)
- O6 fixture determinism (`scripts/inventory_sp5_catalog.py --generated-at "2026-12-06T07:42:00Z"`) -> **EXIT 0** (`O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False`, `OVER_600=[]`)
- Line-count budget: `OVER_600=[]` (`_host_path.py` = `129`, `catalog_import.py` = `580`, `domain/catalog/__init__.py` = `388`, `_license_evidence.py` = `599`).

---

## Detailed 3-Part Fix Notes

### 1. Codex R15-1 + Subagent Finding 2 — Single-Pass Deterministic URL & Host-Path Parser

- **Invariant:** A portable metadata validator must determine URL boundaries and host-path syntax through a single deterministic grammar applied uniformly at every creation, serialization, and reload boundary.
- **Sibling sweep:** Audited every boundary invoking `contains_host_path` or `has_host_path_in_json`:
  - Created `src/superbrain/ports/_host_path.py` (`:1-129`, pure stdlib + `ipaddress`, re-exported via `src/superbrain/ports/catalog_import.py:28`): `_is_valid_http_authority` (`:13-54`) validates optional RFC 3986 `userinfo@`, bracketed IPv6 literals via `ipaddress.IPv6Address`, hostname labels with optional single trailing FQDN dot, and optional numeric ports `1..65535`; `_strip_http_urls` (`:57-100`) replaces valid `http://` / `https://` tokens using an explicit parenthesis stack for arbitrarily nested path parens while recovering cleanly from unclosed `(` without rewinding index `i` and without `.lower()` index drift on characters like `İ`; `contains_host_path` (`:103-126`) scans the cleaned string once for `file://`, `//`, `\`, Windows drive prefixes `[A-Za-z]:[/\\]`, and any non-embedded `/` other than space-flanked prose separators (`prev_is_ws and next_is_ws` with `seen_non_ws`).
  - Checked all direct & indirect boundaries inheriting `contains_host_path`: `ProvenanceRecord.__post_init__` (`catalog_import.py:305-318`), `BundledResourceSpec.__post_init__` (`catalog_import.py:357-373`), `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:142-198`), `DecisionNeededEntry.__post_init__` (`__init__.py:243-282`), `CatalogInventoryReport.__post_init__` (`__init__.py:315-332`), `DecisionsNeededReport.__post_init__` (`__init__.py:355-366`), `_license_evidence.py::normalize_license_label` (`:248-269`), and `scripts/inventory_sp5_catalog.py` (`_serialize_report_bytes` `:1159-1163`, `load_verified_inventory_generation` `:1474-1564`). Checked `normalize_bundle_rel_path` (`catalog_import.py`), `SkillRef`, and `ImportTargetScope` (`catalog_import.py`): unchanged and stricter/disjoint.
  - Verified `0` hits across all 3 committed O6 JSON fixtures (`448 / 190 / 20`, `O6_DIFF_BYTES=0`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure stateless parser).
  2. Restore, rollback & migration: `holds` (committed O6 JSON fixtures reproduce with `0` byte diff).
  3. Old binaries / version fences: `holds` (`load_verified_inventory_generation` applies the unified parser to reloaded entries and `scan_metadata`).
  4. Every path to the same invariant: `fixed here` (all port, domain, label-normalizer, serializer, and reload callers use `contains_host_path` in `_host_path.py`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (strictly monotonic `O(N)` single pass eliminates regex backtracking).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` rejects unsafe paths across all 3 fields with `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (bare `/`, `/[foo]`, `/(bar)`, delimited 1-segment space roots, `=` / `)` concatenations, unclosed URL `(`, and malformed `[not-ipv6]` all fail closed while IPv6, `userinfo@`, FQDN trailing dots, and nested URL parens pass).
  8. What actually left & to whom: `fixed here` (prevents regex-edge path leaks while preserving complex RFC 3986 upstream URLs).
  9. The world outside the daemon: `fixed here` (handles mixed OS roots, Unicode/punctuation folder names, IPv6 mirrors, and Markdown links consistently).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2816-2964` covers every new negative/positive vector across direct `contains_host_path`, `ProvenanceRecord.to_dict()`/`from_dict()`, `BundledResourceSpec`, `InventoryEntry`, `DecisionNeededEntry`, and report constructors).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §1 & §4 path-hygiene rules hold uniformly).

### 2. Codex R15-2 + Subagent Finding 1 — Linear `O(N)` Complexity & Bounded Lock-Held Report Read

- **Invariant:** Untrusted or disk-loaded string validation executing within shared size budgets or exclusive locks must enforce explicit byte limits and worst-case linear time complexity.
- **Sibling sweep:** Audited every caller reachable on large payloads or under locks:
  - `_strip_http_urls` (`src/superbrain/ports/_host_path.py:57-100`) and `contains_host_path` (`:103-126`) advance index `i` monotonically across every branch (even on unclosed `(`, writing `value[open_parens[0] : j]` and setting `i = j` rather than rescanning) with zero regex backtracking (`O(N)` worst-case).
  - `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1498-1499`) enforces `path.stat().st_size > MAX_INVENTORY_REPORT_BYTES` (`32 * 1024 * 1024`, `:1458`) before `path.read_bytes()` inside `_inventory_publish_lock(resolved_dir)`.
  - Checked `ImportCandidate` size bounds (`MAX_SINGLE_RESOURCE_BYTES = 2 * 1024 * 1024`, `MAX_IMPORT_TOTAL_BYTES = 16 * 1024 * 1024` in `catalog_import.py:31-32`) feeding `validate_import_candidate` -> `normalize_license_label` -> `contains_host_path`: all now execute linearly.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (read-side validation bound before parsing).
  2. Restore, rollback & migration: `holds` (O6 JSON files sit far below `32 MiB` and reproduce with `O6_DIFF_BYTES=0`).
  3. Old binaries / version fences: `holds` (oversized report raises `ErrorCode.INTEGRITY_FAILURE`).
  4. Every path to the same invariant: `fixed here` (`contains_host_path` is strictly `O(N)` for both direct metadata, `validate_import_candidate` resource bytes, `CatalogInventoryReport`, and `load_verified_inventory_generation`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (lock hold under `_inventory_publish_lock` is bounded both by `MAX_INVENTORY_REPORT_BYTES` and strict `O(N)` parsing/scanning).
  6. Authority, identity & scope: `holds` (no change to authorization checks).
  7. Fail closed at limits & unknown: `fixed here` (files `> 32 MiB` fail closed with `ErrorCode.INTEGRITY_FAILURE`; adversarial whitespace/paren inputs stay linear).
  8. What actually left & to whom: `holds` (prevents DoS stall before report validation or publication).
  9. The world outside the daemon: `fixed here` (protects verified readers against oversized/adversarial on-disk JSON reports).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2895-2920` benchmarks 20k vs 100k matching whitespace, non-matching whitespace prose, repeated unclosed parens, and deep balanced parens, plus 16 KB `CatalogInventoryReport` `< 0.5s` check).
  11. The document agrees with itself: `fixed here` (complexity note now accurately describes the single-pass parser in `_host_path.py`, removing the prior regex claim).

### 3. Codex R15-3 — Complementary `_FrozenJsonList` Equality & Inequality

- **Invariant:** A frozen sequence wrapper that supports equality against standard JSON lists must implement complementary inequality semantics for both operand orders.
- **Sibling sweep:** Checked `_FrozenJsonList` (`src/superbrain/domain/catalog/__init__.py:54-66`) and all frozen report attributes (`CatalogInventoryReport.scan_metadata`, `CatalogInventoryReport.summary`, `DecisionsNeededReport.summary`). Added `_FrozenJsonList.__ne__` (`:64-66`) delegating to `not eq` when `self.__eq__(other)` is implemented. Checked `MappingProxyType`: Python `dict.__ne__` and `MappingProxyType` already preserve complementary `!=` recursively via element comparison once `__ne__` is defined on `_FrozenJsonList`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (in-memory sequence comparator).
  2. Restore, rollback & migration: `holds` (frozen reports preserve equality across `replace()` and reloads).
  3. Old binaries / version fences: `not applicable` (in-memory wrapper API).
  4. Every path to the same invariant: `fixed here` (both `frozen_list != list` and `list != frozen_list`, nested inside `MappingProxyType`, and across `replace()` return consistent booleans).
  5. Concurrency, shutdown & cutoffs: `not applicable` (pure value comparison).
  6. Authority, identity & scope: `holds` (immutability preserved).
  7. Fail closed at limits & unknown: `holds` (mismatched lists return `False` for `==` and `True` for `!=`).
  8. What actually left & to whom: `holds` (no change to serialized JSON output).
  9. The world outside the daemon: `not applicable` (Python wrapper comparator).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2979-2991` verifies both `==` and `!=` in both operand directions and after `replace()`).
  11. The document agrees with itself: `holds` (wrapper behavior matches frozen JSON snapshot expectations).

### 4. Codex R15-4 — Reject Non-Standard JSON Constants on Reload and Manifest Parse

- **Invariant:** JSON parsers ingesting persisted reports or external manifests must reject non-standard floating-point constants so only strictly compliant JSON values enter validated structures.
- **Sibling sweep:** Audited every `json.loads` call in SP5 catalog/inventory code:
  - `scripts/inventory_sp5_catalog.py::load_verified_inventory_generation` (`:1461-1462, 1500-1524`): added `parse_constant=_reject_json_constant` (`NaN`, `Infinity`, `-Infinity` raise `ValueError` -> `BrainError(ErrorCode.INTEGRITY_FAILURE, f"corrupt or truncated inventory report: {name}")`) and added `validate_json(scan_meta)` inside `load_verified_inventory_generation` (`:1521-1524`).
  - `src/superbrain/domain/catalog/_license_evidence.py::extract_manifest_license_values` (`:229-245`): added `_reject_const` via `parse_constant=_reject_const` so non-standard constants in JSON manifests fail closed as `(UNRECOGNIZED_LABEL,)`.
  - Checked `tests/domain/test_sp5_catalog_import.py` and `CatalogInventoryReport.__post_init__` / `DecisionsNeededReport.__post_init__`: constructors already invoke `validate_json`, which rejects non-finite floats (`math.isfinite`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (strict JSON decoding and validation).
  2. Restore, rollback & migration: `holds` (finite floats in O6 and test metadata reload cleanly).
  3. Old binaries / version fences: `fixed here` (non-standard JSON constants on disk fail closed with `INTEGRITY_FAILURE` during generation loading).
  4. Every path to the same invariant: `fixed here` (both report reloader and manifest license parser pass `parse_constant`).
  5. Concurrency, shutdown & cutoffs: `holds` (stateless constant rejection callback).
  6. Authority, identity & scope: `holds` (unparseable/non-standard manifests cannot bypass license extraction).
  7. Fail closed at limits & unknown: `fixed here` (`NaN`, `Infinity`, `-Infinity` fail closed in both report loader and manifest extractor).
  8. What actually left & to whom: `holds` (serialized outputs use `allow_nan=False`).
  9. The world outside the daemon: `fixed here` (tampered files with synchronized digests carrying `NaN`/`Infinity` fail closed).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3048, 3071, 3121-3136` tests finite float `1.25` positive twin alongside `NaN` / `Infinity` reload rejection and manifest `NaN` rejection).
  11. The document agrees with itself: `holds` (strict JSON contract matches `sp5-b-license-import-inventory.md` §4).

### 5. Codex R15-5 — Isolated Serializer Guard Double & Exact Reload Diagnostics

- **Invariant:** Every defensive validation layer must have an oracle that exercises its failure path independently of upstream guards and asserts exact expected diagnostic messages.
- **Sibling sweep:** Audited `_serialize_report_bytes` (`scripts/inventory_sp5_catalog.py:1159-1163`), `write_inventory_reports` (`:1340-1381`), `load_verified_inventory_generation` (`:1474-1564`), and reload tamper tests in `tests/domain/test_sp5_catalog_import.py`. Added `_StubReport` (`:3013-3028`) to feed an un-frozen unsafe dict directly into `_serialize_report_bytes` (proving `ErrorCode.INTEGRITY_FAILURE` and exact `"integrity_failure: host path prohibited in serialized report"`), plus a positive twin with valid nested URL bytes; tightened `exc_rl1`–`exc_rl4` and `exc_const` (`:3087-3134`) to assert full diagnostic strings including `"inventory_local_skills_v1.json"`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (serializer boundary & tamper oracle isolation).
  2. Restore, rollback & migration: `holds` (no production semantics altered).
  3. Old binaries / version fences: `not applicable` (unit oracle tightening).
  4. Every path to the same invariant: `fixed here` (`_StubReport` isolates `_serialize_report_bytes` independently of `CatalogInventoryReport` freeze guards).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous serialization & tamper tests).
  6. Authority, identity & scope: `holds` (exact diagnostic checks preserve distinct failure causes).
  7. Fail closed at limits & unknown: `fixed here` (verified exact full error string on unsafe serializer input and all reload tamper paths).
  8. What actually left & to whom: `fixed here` (`_StubReport` confirms zero bytes are returned on unsafe serializer input).
  9. The world outside the daemon: `holds` (verifies exact error reporting per file name during tamper reload).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3013-3028, 3087-3134`).
  11. The document agrees with itself: `holds` (claims in this fix note match exact test doubles and full message assertions).

### 6. Codex R15-6 + Subagent Finding 3 — Exact Fixture/Resource Assertions & `r14-fix-note.md` Span Erratum

- **Invariant:** Documentation claims about test coverage, positive twins, and code spans must reflect exact assertions and inclusive line ranges verified against the committed files.
- **Sibling sweep:** Audited all fixture assertions in `tests/domain/test_sp5_catalog_import.py:2607-2708`, positive round-trip assertions at `:3039-3071`, reload tamper checks at `:2501-2514` & `:3185-3205`, and every span in `docs/reviews/2026-12-06-sp5-parallel-r14-fix-note.md`:
  1. Added `obligations == ()` assertions across `tilde-gpl`, `tilde-arr`, `deep-prop`, `tilde-gpl-pure`, `tilde-arr-pure`, `deep-prop-pure`, `fenced-spdx-deep-prop`, and `real-bad-spdx-deep-prop` (`:2607-2659`).
  2. Added `assert len(asset_e.bundled_resources) == 2` before keying by `rel_path` (`:2668-2688`) and added `len(fclean_e.bundled_resources) == 1` + exact `"LICENSE"` `bundled_resources[0].license_info` assertion (`:2697-2708`).
  3. **Erratum for `r14-fix-note.md`:**
     - `r14-fix-note.md:40`: `scripts/inventory_sp5_catalog.py::_build_entry` full body spanned `:699-903` (cited as `:699-720`), and `load_verified_inventory_generation` ended at `:1549` at `R15_SHA` (cited as `:1469-1552`; now `:1474-1564` at HEAD).
     - `r14-fix-note.md:52, 73, 79, 92, 98, 109`: R14 `test_sp5_catalog_import.py` spans were off by 1 trailing line (`:2654-2692`, `:2754-2779`, `:2800-2895`, `:2935-3019`).
     - `r14-fix-note.md:80`: in `:2935-2974` (`:3030-3071` at HEAD), `source_origin` tested `"https://example.org/org//repo/releases"`, `scan_metadata["upstream_urls"]` held multiple URL variants, and `scan_metadata["nested"]` held `{"note": "clean"}` (`{"note": "clean", "score": 1.25}` at HEAD) — not multiple URL forms inside `scan_metadata["nested"]`.
     - `r14-fix-note.md:84`: duplicate-key and `RecursionError` reload tests sit at `:2501-2514` (`:3067-3087` at `R15_SHA`, now `:3185-3205`, is the 4,301-digit oversized-integer check).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test assertion & documentation precision).
  2. Restore, rollback & migration: `holds` (no change to runtime code or O6 fixtures).
  3. Old binaries / version fences: `not applicable` (test oracle & documentation erratum).
  4. Every path to the same invariant: `fixed here` (all `by_rel` test cases now lock `obligations` and full `bundled_resources` counts/metadata).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous fixture checks).
  6. Authority, identity & scope: `holds` (resource counts and obligations verified alongside rights).
  7. Fail closed at limits & unknown: `fixed here` (prevents duplicate-path dict overwrite masking extra resources on `asset-tilde-gpl` and verifies `fenced-clean` LICENSE asset).
  8. What actually left & to whom: `holds` (`fenced-clean` and `asset-tilde-gpl` export flags verified).
  9. The world outside the daemon: `holds` (no behavioral change).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2607-2708`, `:2501-2514`, `:3030-3136`, `:3185-3205`).
  11. The document agrees with itself: `fixed here` (all spans in this R15 note verified programmatically against current HEAD and all inaccuracies in `r14-fix-note.md` corrected in the erratum above).
