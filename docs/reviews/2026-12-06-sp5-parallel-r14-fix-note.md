# SP5 Parallel Work — Round 14 Remediation Fix Note

- **Target Commit:** Round 15 remediation commit on `sp5_parallel_work` (following R14 `8a6db92b90b37a2746da7a7f149a0e64f605863c`)
- **Review Inputs Closed:** Codex CLI R14 (`codex-sp5-review-r14.md`: `R14-1` P2, `R14-2` P2, `R14-3` P3, `R14-4` P3) + Independent `research` subagent `3c7ed29e` R14 review (`Subagent P3-1`, `Subagent P3-2`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R14-1 + Subagent P3-1 | P2 / P3 | Upgrade `_HTTP_URL_RE` for RFC 3986 IPv6 literals, optional ports, and balanced path parentheses; broaden `_HOST_PATH_RE` to Unicode/sigil/leading-space POSIX roots and delimiter-separated URL+path payloads (`contains_host_path`) | Fixed & tested |
| Codex R14-2 | P2 | Deep-freeze `CatalogInventoryReport` (`scan_metadata`, `summary`) and `DecisionsNeededReport` (`summary`) via `_FrozenJsonList` + nested `MappingProxyType`, return isolated deep copies from `to_dict()`, and re-check `has_host_path_in_json(payload)` in `_serialize_report_bytes` | Fixed & tested |
| Codex R14-3 | P3 | Synchronize `inventory_decisions_needed_v1.json["summary"]["source_report_digests"]` in reload tamper fixtures so each tampered field isolates its own guard (`malformed inventory entry payload` / `invalid or unsafe scan_metadata`) and verify valid URLs inside `scan_metadata` | Fixed & tested |
| Codex R14-4 | P3 | Lock exact `skill_license` and `bundled_resources` `LicenseInfo` metadata (`status`, `spdx_or_label`, `evidence_sources`, `conflicts`, `obligations`), rights, and gaps on `asset-tilde-gpl` and `fenced-clean` | Fixed & tested |
| Subagent R14 P3-2 | P3 | Record exact complete function spans correcting `docs/reviews/2026-12-06-sp5-parallel-r13-fix-note.md` (`scan_markdown_fences` `:63-90`, `normalize_license_label` `:246-267`) | Documented |

---

## Verification Gate Summary (Post-Final Edit)

- `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
- `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 588 source files`)
- `uv run --locked lint-imports` -> **EXIT 0** (`Analyzed 293 files, 1942 dependencies`, `Contracts: 2 kept, 0 broken`)
- `uv run --locked pytest -q` across all 5 SP5 suites (`test_sp5_catalog_import.py`, `test_sp5_jev_policy.py`, `test_sp5_lesson_conflict_merge.py`, `test_sp5_lesson_lifecycle.py`, `test_sp5_offline_eval.py`) -> **EXIT 0** (`99 passed in 11.24s`)
- `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` -> **EXIT 0** (`740 passed, 12 skipped in 123.40s`)
- O6 fixture determinism (`scripts/inventory_sp5_catalog.py --generated-at "2026-12-06T07:42:00Z"`) -> **EXIT 0** (`O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False`, `OVER_600=[]`)
- Line-count budget: `OVER_600=[]` (`src/superbrain/ports/catalog_import.py` = `597` lines, `src/superbrain/domain/catalog/__init__.py` = `384` lines, `src/superbrain/domain/catalog/_license_evidence.py` = `597` lines).

---

## Detailed 3-Part Fix Notes

### 1. Codex R14-1 + Subagent P3-1 — RFC 3986 HTTP/HTTPS Preservation & Unicode/Sigil/Space POSIX Path Detection

- **Invariant:** A portable host-path classifier must recognize OS filesystem syntax across arbitrary characters while stripping well-formed HTTP/HTTPS URLs according to standard authority and path grammar.
- **Sibling sweep:** Audited every boundary invoking `contains_host_path` or `has_host_path_in_json`:
  - `_HTTP_URL_RE`, `_HOST_PATH_RE`, `contains_host_path` (`src/superbrain/ports/catalog_import.py:118-133`): `_HTTP_URL_RE` now matches IPv6 bracketed authorities (`\[[0-9A-Fa-f:.]+\]`), standard hostnames (`[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?`), optional `:port`, and RFC 3986 path/query/fragment tokens including balanced single-level parentheses (`\([A-Za-z0-9._~:/?#@!$&*+,;=%-]*\)`), excluding non-URL delimiters like `|`, `^`, quotes, backticks, `<`, `>`, `{`, `}`, `[`, `]`, and `\`. `_HOST_PATH_RE` replaces the ASCII-only root character class with `(?<![\w.+%-])/[^\s/<>\"'`()\[\]{}]+` (catching Unicode, sigil `@`/`$`/`~`, and mixed roots) plus `^\s*/\s+\S` and `(?:^|[\"'`<(\[{,;:|])/\s+[^\r\n/]*\S/[^\s<>\"'`()\[\]{}]` (catching space-prefixed standalone or delimited roots while preserving prose license strings like `Apache-2.0 / MIT (conflict)` and `MIT / Apache-2.0 / BSD-3-Clause`).
  - Checked all direct callers: `ProvenanceRecord.__post_init__` (`catalog_import.py:322-335`), `BundledResourceSpec.__post_init__` (`catalog_import.py:374-390`), `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:138-194`), `DecisionNeededEntry.__post_init__` (`__init__.py:239-278`), `CatalogInventoryReport.__post_init__` (`__init__.py:311-328`), `DecisionsNeededReport.__post_init__` (`__init__.py:351-362`), `_license_evidence.py::normalize_license_label` (`:246-267`), and `scripts/inventory_sp5_catalog.py` (`_sanitize_external_name` `:690-696`, `_build_entry` `:699-720`, `_serialize_report_bytes` `:1159-1163`, `load_verified_inventory_generation` `:1469-1552` with `scan_metadata` check `:1506-1509`).
  - Verified `0` hits across all 3 committed O6 fixtures (`448 / 190 / 20`, `O6_DIFF_BYTES=0`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure stateless classifier).
  2. Restore, rollback & migration: `holds` (committed O6 JSON fixtures reproduce with `0` byte diff).
  3. Old binaries / version fences: `holds` (`load_verified_inventory_generation` enforces the updated classifier across entries and `scan_metadata`).
  4. Every path to the same invariant: `fixed here` (all domain models, label normalizer, scanner serializer, and reload verifier inherit the single `contains_host_path` rule).
  5. Concurrency, shutdown & cutoffs: `holds` (disjoint linear regex alternatives execute synchronously in `O(N)` with no shared mutable state).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` identity/category/origin continue enforcing `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (Unicode, sigil, space-prefixed, bracketed, mixed-separator, and delimiter-concatenated host paths fail closed, while valid IPv6/port/parenthesized HTTPS URLs pass cleanly).
  8. What actually left & to whom: `fixed here` (prevents Unicode/sigil/space-prefixed local roots from leaking through portable metadata while retaining legitimate IPv6 and Wikipedia-style HTTPS origins).
  9. The world outside the daemon: `fixed here` (handles non-ASCII OS directories, `@`/`$` paths, IPv6 mirrors, and Markdown/parenthesized URLs).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2799-2894` adds negative vectors for Unicode/sigil/space/delimiter-concatenated paths and positive `contains_host_path` + `ProvenanceRecord.to_dict()`/`from_dict()` twins for IPv6, `:port`, and balanced-paren URLs).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §1 & §4 path-hygiene rules hold uniformly).

### 2. Codex R14-2 — Deep Immutable Freezing of Report Metadata & Serializer Boundary Check

- **Invariant:** Container models holding nested structured metadata must deeply isolate and freeze all nested mappings and sequences at validation time so post-validation mutation cannot alter serialized output.
- **Sibling sweep:** Audited every structured report/dataclass container in SP5:
  - Added `_FrozenJsonList`, `_thaw_json_value`, `_thaw_json_mapping`, `_freeze_json_value`, and `_freeze_json_mapping` (`src/superbrain/domain/catalog/__init__.py:54-95`), guarding recursion depth (`except RecursionError -> BrainError(ErrorCode.INVALID_INPUT)`). `CatalogInventoryReport.__post_init__` (`:321-328`) and `DecisionsNeededReport.__post_init__` (`:358-362`) now deeply thaw caller inputs into isolated `dict`/`list` containers, validate JSON schema & `has_host_path_in_json`, and freeze back into nested `MappingProxyType` and `_FrozenJsonList` instances.
  - `CatalogInventoryReport.to_dict` (`:330-338`) and `DecisionsNeededReport.to_dict` (`:364-371`) return fresh deep-thawed copies so mutating a returned `to_dict()` payload cannot mutate the report instance.
  - Checked sibling catalog models: `LicenseInfo` (all `str` and `tuple[str, ...]` of `str`), `SkillRef` (all `str`/`int`), `ProvenanceRecord` (all `str`/`bool`), `BundledResourceSpec` (scalars + `LicenseInfo`), `InventoryEntry` (scalars + tuples + `LicenseInfo`), and `DecisionNeededEntry` (scalars + tuples) hold only immutable scalars/tuples; `CatalogPolicySnapshot` uses `frozenset[str]`; `ImportValidationResult` returns fresh lists/dicts in `to_dict()`.
  - Added defense-in-depth check in `scripts/inventory_sp5_catalog.py::_serialize_report_bytes` (`:1159-1163`) inspecting the exact `to_dict()` payload with `has_host_path_in_json(payload)` right before `json.dumps` and digesting.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (in-memory frozen model construction and pre-temp-write serialization guard).
  2. Restore, rollback & migration: `holds` (existing O6 outputs and equality checks with `Mapping`/`list` remain intact with `O6_DIFF_BYTES=0`).
  3. Old binaries / version fences: `holds` (`schema_version` and closed report schemas unchanged).
  4. Every path to the same invariant: `fixed here` (blocks mutation via caller aliases, nested field attribute access, and `to_dict()` copies, backed by `_serialize_report_bytes` check).
  5. Concurrency, shutdown & cutoffs: `holds` (deep-frozen mappings/sequences prevent cross-thread accidental mutation of shared report snapshots; `RecursionError` trapped safely).
  6. Authority, identity & scope: `holds` (no change to approval scope or provenance bindings).
  7. Fail closed at limits & unknown: `fixed here` (nested dict keys/values and list items in `scan_metadata`/`summary` fail closed at construction and pre-serialization, including `RecursionError` trapping).
  8. What actually left & to whom: `fixed here` (`_serialize_report_bytes` asserts `not has_host_path_in_json(payload)` on the exact JSON dict serialized to bytes).
  9. The world outside the daemon: `fixed here` (caller-owned nested dicts/lists mutated after report creation cannot alter bytes written to disk).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2753-2778, 2896-2974` tests constructor nested key/value/list failures, caller alias mutation, `TypeError` on proxy writes, `to_dict()` mutation isolation, and serialized report round-trips).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §4 serialized generation guarantees hold end-to-end).

### 3. Codex R14-3 — Digest-Synchronized Reload Tamper Tests & `scan_metadata` Positive/Error Oracles

- **Invariant:** Tamper-rejection tests for multi-file linked artifacts must keep upstream integrity linkages consistent with the tampered target file and assert the targeted guard's error message so earlier checksum failures cannot mask broken validation logic.
- **Sibling sweep:** Audited all reload tamper tests in `tests/domain/test_sp5_catalog_import.py` and error paths in `scripts/inventory_sp5_catalog.py::load_verified_inventory_generation` (`:1469-1552`). Updated `:2934-3018` so:
  - Positive twin puts valid IPv6/port/parenthesized/`//` HTTPS URLs directly into both `source_origin` and `scan_metadata` (`upstream_urls` + nested dict), writes via `write_inventory_reports`, and reloads cleanly via `load_verified_inventory_generation`.
  - `_write_tampered_and_sync_digest` recomputes `digest_bytes(loc_path.read_bytes())` and writes it into `inventory_decisions_needed_v1.json["summary"]["source_report_digests"]["inventory_local_skills_v1.json"]` before calling `load_verified_inventory_generation`, bypassing digest mismatch checks and hitting each individual guard (`malformed inventory entry payload` for tampered entry `source_origin="/資料/技能"`, and `invalid or unsafe scan_metadata` for nested leak value, nested key `"/workspaces/team/project"`, and non-dict `["not-a-dict"]` `scan_metadata`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (reload verification oracle).
  2. Restore, rollback & migration: `holds` (existing duplicate-key and recursion-depth tamper tests checked and preserved cleanly at `:3067-3087`).
  3. Old binaries / version fences: `holds` (verifies coherent v1 generation loading).
  4. Every path to the same invariant: `fixed here` (isolates entry constructor path check, nested `scan_metadata` value check, nested `scan_metadata` key check, and `scan_metadata` dict type check).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous test assertions inside single-process lock).
  6. Authority, identity & scope: `holds` (`source_report_digests` stays bound identically during isolated field tamper).
  7. Fail closed at limits & unknown: `fixed here` (each tampered case verifies both `ErrorCode.INTEGRITY_FAILURE` and its distinct diagnostic message).
  8. What actually left & to whom: `fixed here` (positive `scan_metadata` URL round-trip proves clean URLs reload cleanly while nested leaks fail closed).
  9. The world outside the daemon: `holds` (models attacker able to rewrite both report and decisions digest map without passing entry/`scan_metadata` path checks).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2934-3018`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §4 & fix-note claims accurately reflect executed checks).

### 4. Codex R14-4 — Exact `asset-tilde-gpl` and `fenced-clean` License Metadata Oracles

- **Invariant:** Classification regression suites covering every fixture in a test pack must assert complete license, right, evidence, conflict, obligation, and bundled-resource metadata fields whenever summarizing full fixture coverage.
- **Sibling sweep:** Audited all assertions in `test_r11_catalog_license_json_and_path_hardening` (`tests/domain/test_sp5_catalog_import.py:2604-2691`). Previous assertions left `asset-tilde-gpl`'s `skill_license` and `bundled_resources` metadata un-pinned and checked only `status` on `fenced-clean`. Updated `:2653-2691` to compare full `LicenseInfo` equality on `asset_e.skill_license`, exact `bundled_resources` key set `{"LICENSE", "references/guide.md"}` and full `LicenseInfo` equality for both bundled resources (`resource_file:LICENSE` MIT verified and `license_clause:references/guide.md` `GPL-3.0 / Proprietary` restricted), plus full `LicenseInfo`, `internal_import_right`, `redistribution_right`, and `missing_evidence_gaps == ()` on `fenced-clean`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test oracle tightening only).
  2. Restore, rollback & migration: `holds` (no change to classifier or O6 fixtures).
  3. Old binaries / version fences: `not applicable` (test assertions only).
  4. Every path to the same invariant: `fixed here` (every fixture in `by_rel` for `tilde-*`, `deep-*`, `fenced-*`, `real-bad-*`, and `asset-tilde-gpl` now locks exact `LicenseInfo`, rights, and gaps).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous scan test).
  6. Authority, identity & scope: `fixed here` (locks both rights and `sp6_public_export_eligible` alongside full `LicenseInfo`).
  7. Fail closed at limits & unknown: `fixed here` (verifies `asset-tilde-gpl`'s bundled `references/guide.md` restricted clause is the sole restriction trigger while `SKILL.md` & `LICENSE` stay verified `MIT`).
  8. What actually left & to whom: `holds` (`sp6_public_export_eligible is False` locked on `asset-tilde-gpl`).
  9. The world outside the daemon: `holds` (models mixed permissive root + degraded restricted bundled asset).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2653-2691`).
  11. The document agrees with itself: `fixed here` (scope claims match exact per-fixture assertions executed in pytest).

### 5. Subagent R14 P3-2 — Complete Function Span Erratum for `r13-fix-note.md`

- **Invariant:** Function span references in review fix notes must span the full function body rather than truncating trailing statements.
- **Sibling sweep:** Re-checked every symbol span cited in `docs/reviews/2026-12-06-sp5-parallel-r13-fix-note.md` against current files on disk:
  1. `r13-fix-note.md:94` cited `src/superbrain/domain/catalog/_markdown_fence.py::scan_markdown_fences` as `:63-86`; complete function body spans **`:63-90`** (lines `87-90` close the returned `MarkdownFenceScan(...)` tuple).
  2. `r13-fix-note.md:52` cited `src/superbrain/domain/catalog/_license_evidence.py::normalize_license_label` as `:246-254`; that slice covers the `contains_host_path` branch while the complete function spans **`:246-267`**.
  3. Stream A/C spans from the R12 erratum (`src/superbrain/domain/selection/jev_policy.py::_send_with_retry` `:279-362`, `tests/domain/test_sp5_lesson_lifecycle.py` `:1217-1241`) were re-verified directly against source files and included in the Round 15 review bundle for independent confirmation.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (documentation precision).
  2. Restore, rollback & migration: `holds` (no code change).
  3. Old binaries / version fences: `not applicable` (documentation erratum).
  4. Every path to the same invariant: `fixed here` (verified all referenced helper spans across `ports/`, `domain/catalog/`, `domain/selection/`, `scripts/`, and `tests/domain/`).
  5. Concurrency, shutdown & cutoffs: `not applicable` (documentation record).
  6. Authority, identity & scope: `not applicable` (documentation record).
  7. Fail closed at limits & unknown: `not applicable` (documentation record).
  8. What actually left & to whom: `not applicable` (documentation record).
  9. The world outside the daemon: `not applicable` (documentation record).
  10. Evidence & oracles: `fixed here` (direct file reads confirmed exact start/end lines of `scan_markdown_fences` `:63-90`, `normalize_license_label` `:246-267`, `_send_with_retry` `:279-362`, and `test_sp5_lesson_lifecycle.py` `:1217-1241`).
  11. The document agrees with itself: `fixed here` (erratum reconciles `r13-fix-note.md` without rewriting historical notes, and all line spans in this Round 14 note match HEAD directly).
