# SP5 Parallel Work — Round 16 Remediation Fix Note

- **Target Commit:** Round 17 remediation commit on branch `sp5_parallel_work` (following R16 `2ab8307fbe0bed659f97a850a1299630eb1c192a`)
- **Review Inputs Closed:** Codex CLI R16 (`R16-1`–`R16-4` P2, `R16-5`–`R16-7` P3) + Independent `research` subagent `4049f32c` R16 review (`Subagent R16-1` P2, `Subagent R16-2`–`R16-4` P3)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex `R16-1` + Subagent `R16-3` | P2 / P3 | Restrict HTTP/HTTPS URL tail scanning to `/?#`, recognize bracketed authority boundaries cleanly, replace matched URLs with inert `"<url>"` tokens, and require a trailing non-whitespace token after `" / "` prose separators | Fixed & tested |
| Codex `R16-2` + Subagent `R16-1` | P2 | Enforce strict ASCII length-bounded `_is_valid_port` and ASCII label endpoints in URL authority validation so non-ASCII digits and huge decimals fail deterministically in `O(1)` without unhandled `ValueError` | Fixed & tested |
| Codex `R16-3` | P2 | Replace separate `stat().st_size` + `read_bytes()` in `load_verified_inventory_generation` with single-handle bounded `handle.read(MAX_INVENTORY_REPORT_BYTES + 1)` inside `try ... except` | Fixed & tested |
| Codex `R16-4` + Subagent `R16-2` | P2 / P3 | Enforce `MAX_INVENTORY_REPORT_BYTES` across all three serialized reports inside `_validate_coherent_reports` before `write_inventory_reports` creates directories or stages files, and add exact boundary tests | Fixed & tested |
| Codex `R16-5` | P3 | Isolate `validate_json(scan_meta)` using valid-JSON overflow floats (`1e999`, `-1e999`) independently of `parse_constant`, and add `-Infinity` coverage | Fixed & tested |
| Codex `R16-6` | P3 | Include report filename in `_parse_inventory_entry_from_dict` diagnostics across both `inventory_agency_agents_v1.json` and `inventory_local_skills_v1.json` | Fixed & tested |
| Codex `R16-7` + Subagent `R16-4` | P3 | Enforce & test `allow_nan=False` in `_serialize_report_bytes`, assert `fclean_e.sp6_public_export_eligible`, add erratum for `r15-fix-note.md`, and label external gate receipts accurately | Fixed & documented |

---

## Verification Gate Summary (Post-Final Edit)

- **External Review Bundle Receipt:** Verbatim gate output recorded in out-of-repo review bundle artifact `r17-gate-receipt.txt` (pre-commit `HEAD` `2ab8307fbe0bed659f97a850a1299630eb1c192a`, `PLATFORM=Windows-11-10.0.26300-SP0`, `PYTHON_VERSION=3.14.3`); this file is **not** a committed repository path and its post-commit `HEAD` and tree hash are appended immediately after creating the commit.
- `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
- `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 589 source files`)
- `uv run --locked lint-imports` -> **EXIT 0** (`Analyzed 294 files, 1943 dependencies`, `Contracts: 2 kept, 0 broken.`)
- `uv run --locked pytest -q` across all 5 SP5 suites (`test_sp5_catalog_import.py`, `test_sp5_jev_policy.py`, `test_sp5_lesson_conflict_merge.py`, `test_sp5_lesson_lifecycle.py`, `test_sp5_offline_eval.py`) -> **EXIT 0** (`100 passed in 9.58s`)
- `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` -> **EXIT 0** (`741 passed, 12 skipped in 119.11s`)
- O6 fixture determinism (`scripts/inventory_sp5_catalog.py --generated-at "2026-12-06T07:42:00Z"`) -> **EXIT 0** (`O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False`, `OVER_600=[]`)

---

## Detailed 3-Part Fix Notes

### 1. Codex `R16-1` + Subagent `R16-3` — URL Authority/Tail Boundaries & Trailing Prose Slashes

- **Invariant:** A token stripper must delimit optional URL tails strictly at valid RFC 3986 tail starters, track structural authority brackets cleanly, and substitute a non-whitespace placeholder so surrounding delimiters and incomplete slash expressions remain inspectable.
- **Sibling sweep:** Audited `_strip_http_urls` and `contains_host_path` in `src/superbrain/ports/_host_path.py` (`:65-153`) and every downstream consumer:
  - `_strip_http_urls` (`src/superbrain/ports/_host_path.py:79-121`) now tracks `in_ipv6` so `[` is accepted inside an authority only at `auth_start` or immediately after `@`, `]` closes only an open IPv6 literal and otherwise terminates the authority before `_is_valid_http_authority`, URL tail scanning runs only when `j < n and value[j] in "/?#"`, and matched URL prefixes become inert `"<url>"` tokens instead of whitespace.
  - `contains_host_path` (`src/superbrain/ports/_host_path.py:134-153`) computes `last_non_ws` in a single linear reverse scan (`:135-137`) and requires `i < last_non_ws` in `next_is_ws` (`:148`) so spaced slashes must be flanked by non-whitespace tokens on both sides while remaining strictly `O(N)`.
  - Verified all callers inheriting `contains_host_path`: `ProvenanceRecord.__post_init__` (`src/superbrain/ports/catalog_import.py:305-318`), `BundledResourceSpec.__post_init__` (`src/superbrain/ports/catalog_import.py:357-373`), `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:142-198`), `DecisionNeededEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:243-282`), `CatalogInventoryReport.__post_init__` (`src/superbrain/domain/catalog/__init__.py:315-332`), `DecisionsNeededReport.__post_init__` (`src/superbrain/domain/catalog/__init__.py:355-366`), `normalize_license_label` (`src/superbrain/domain/catalog/_license_evidence.py:248-269`), `_serialize_report_bytes` (`scripts/inventory_sp5_catalog.py:1160-1168`), and `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1542-1549`). Verified O6 fixtures reproduce identically (`O6_DIFF_BYTES=0`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure stateless classifier).
  2. Restore, rollback & migration: `holds` (O6 fixture generation reproduces with `O6_DIFF_BYTES=0`).
  3. Old binaries / version fences: `holds` (strict `load_verified_inventory_generation` uses the updated classifier on entries and `scan_metadata`).
  4. Every path to the same invariant: `fixed here` (constructor, normalizer, serializer, and verified reload paths all delegate to `contains_host_path`).
  5. Concurrency, shutdown & cutoffs: `holds` (single-pass monotonic index advancement and single `O(N)` reverse whitespace bound remain strictly linear).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` continues raising `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (paths appended via `(`, `[` without `/?#` or incomplete trailing slashes fail closed).
  8. What actually left & to whom: `fixed here` (`_serialize_report_bytes` and constructors reject adjacent local paths appended immediately after valid authorities).
  9. The world outside the daemon: `fixed here` (Markdown bracketed bare-authority URLs like `[https://example.org]` and dual-URL `"A / B"` labels pass while appended paths fail closed).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2866-2899, 2941-2974` covers negative and positive twins across `contains_host_path`, `ProvenanceRecord`, and report/entry constructors).
  11. The document agrees with itself: `holds` (matches SP5 Stream B portable metadata hygiene requirements).

### 2. Codex `R16-2` + Subagent `R16-1` — Strictly ASCII Bounded Port & Host Label Validation

- **Invariant:** Authority validation must accept only ASCII syntax within statically bounded lengths before numeric conversion so malformed or oversized fields never trigger runtime parsing exceptions or superlinear cost.
- **Sibling sweep:** Audited every numeric conversion and alphanumeric predicate in `src/superbrain/ports/_host_path.py`:
  - Added `_is_valid_port` (`src/superbrain/ports/_host_path.py:13-20`) requiring `1 <= len(port_str) <= 5`, `port_str[0] != "0"`, `port_str.isascii()`, `port_str.isdigit()`, and `int(port_str) <= 65535`.
  - Applied `_is_valid_port` uniformly to both the IPv6 bracketed authority port branch (`:42-44`) and the hostname authority port branch (`:48-50`) inside `_is_valid_http_authority`.
  - Tightened host label endpoint checks (`:57-62`) to `(lbl[0].isascii() and lbl[0].isalnum())` and `(lbl[-1].isascii() and lbl[-1].isalnum())` alongside `_HOST_LABEL_CHARS`.
  - Checked `parse_constant` and oversized integer handling (`tests/domain/test_sp5_catalog_import.py:3236-3256`) and Windows drive letter check (`src/superbrain/ports/_host_path.py:142-144`, already `.isascii() and .isalpha()`): no other unchecked `int()` or non-ASCII `.isdigit()`/.`isalnum()` call exists in `_host_path.py`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure input syntax validator).
  2. Restore, rollback & migration: `holds` (valid ports `1..65535` unchanged; O6 `O6_DIFF_BYTES=0`).
  3. Old binaries / version fences: `holds` (malformed persisted `scan_metadata` URLs now raise `ErrorCode.INTEGRITY_FAILURE` instead of unhandled `ValueError`).
  4. Every path to the same invariant: `fixed here` (IPv6 port branch, hostname port branch, label endpoints, constructors, serializer, and verified reloader all share `_is_valid_port` and ASCII label checks).
  5. Concurrency, shutdown & cutoffs: `fixed here` (5-character port length cap prevents `sys.set_int_max_str_digits` `ValueError` and guarantees `O(1)` conversion cost even on 5,000-digit ports).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` classifies invalid-port URL + path strings deterministically as `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (ports `0`, leading-zero ports, `65536`, 5,000-digit ports, superscript digits, and non-ASCII digits all fail closed cleanly).
  8. What actually left & to whom: `holds` (no change to outbound payload format; prevents exception leakage on malformed URLs).
  9. The world outside the daemon: `fixed here` (untrusted external JSON on disk containing non-ASCII port strings fails closed inside `ErrorCode.INTEGRITY_FAILURE` rather than crashing).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2869-2890, 2949-2951, 3176-3184` tests Unicode superscript/Arabic digits, `0`, `080`, `65536`, 5,000-digit ports, reload `INTEGRITY_FAILURE`, and positive twins `1` / `65535`).
  11. The document agrees with itself: `holds` (matches SP5 catalog error contract).

### 3. Codex `R16-3` — Single-Handle Bounded Read on Verified Inventory Generation Reload

- **Invariant:** Size enforcement on an untrusted on-disk file must bound the bytes read directly from the open file handle rather than relying on a separate path metadata lookup.
- **Sibling sweep:** Audited every file read in `scripts/inventory_sp5_catalog.py`:
  - `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1508-1533`): inside `_inventory_publish_lock`, checks `path.is_file()` within `try ... except OSError`, opens the file once via `with path.open("rb") as handle: raw = handle.read(MAX_INVENTORY_REPORT_BYTES + 1)` catching `FileNotFoundError -> missing inventory report` and other `OSError -> corrupt or truncated inventory report`, and rejects `len(raw) > MAX_INVENTORY_REPORT_BYTES` (`INTEGRITY_FAILURE`, `oversized inventory report: {name}`) before UTF-8/JSON decoding. Removed `path.stat().st_size` and `path.read_bytes()`.
  - Audited other read helpers in `scripts/inventory_sp5_catalog.py`: `_hash_bundle_files` (`_license_evidence.py` / `catalog_import.py` caps), `verify_inventory_generation` (`:1600-1602`) delegates directly to `load_verified_inventory_generation`.
- **Lens table:**
  1. Crash between durable steps: `holds` (read-only verification inside `_inventory_publish_lock` leaves files untouched).
  2. Restore, rollback & migration: `holds` (existing valid v1 reports well below 32 MiB load identically).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved across missing, directory, OSError, and over-limit reports).
  4. Every path to the same invariant: `fixed here` (`verify_inventory_generation` and `load_verified_inventory_generation` share the single bounded handle-read implementation).
  5. Concurrency, shutdown & cutoffs: `fixed here` (lock-held memory allocation and I/O cannot exceed `MAX_INVENTORY_REPORT_BYTES + 1` bytes per report even if an uncoordinated process appends to the file after open).
  6. Authority, identity & scope: `holds` (no change to directory scoping or SHA-256 verification).
  7. Fail closed at limits & unknown: `fixed here` (`len(raw) > MAX_INVENTORY_REPORT_BYTES`, `FileNotFoundError`, directory targets, and `OSError` all map to `ErrorCode.INTEGRITY_FAILURE`).
  8. What actually left & to whom: `holds` (read-only path).
  9. The world outside the daemon: `fixed here` (an uncoordinated writer growing or replacing the target file between existence check and read cannot bypass the memory cap).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3292-3328, 3344-3349, 3401-3412, 3451-3457` verifies `Path.read_bytes` is never called, `handle.read(limit + 1)` exact byte cap, `limit` pass vs `limit - 1` fail across all 3 reports, and directory-at-path fail-closed behavior).
  11. The document agrees with itself: `holds` (matches SP5 reader resource-bound contract).

### 4. Codex `R16-4` + Subagent `R16-2` — Writer/Reader Parity on `MAX_INVENTORY_REPORT_BYTES`

- **Invariant:** A publisher must enforce the same serialized size ceiling as its paired verifier before creating target directories or staging files onto disk.
- **Sibling sweep:** Audited serialization and publication paths in `scripts/inventory_sp5_catalog.py`:
  - Moved `MAX_INVENTORY_REPORT_BYTES = 32 * 1024 * 1024` (`:1155`) ahead of `_serialize_report_bytes`.
  - `_validate_coherent_reports` (`:1273-1349`) now validates `len(raw_payload) > MAX_INVENTORY_REPORT_BYTES` across all three serialized payloads (`inventory_agency_agents_v1.json`, `inventory_local_skills_v1.json`, `inventory_decisions_needed_v1.json`, `:1342-1348`) and raises `BrainError(ErrorCode.INTEGRITY_FAILURE, f"oversized inventory report: {fname}")`.
  - Because `write_inventory_reports` (`:1352-1393`) calls `_validate_coherent_reports` before `output_dir.mkdir(...)` and before `_inventory_publish_lock(...)`, oversized generations fail atomically before touching disk or replacing an existing readable generation.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (oversized rejection happens prior to `mkdir`, temp-file staging, and `os.replace`, preserving any existing generation byte-for-byte).
  2. Restore, rollback & migration: `holds` (published generations within the limit remain readable across restarts).
  3. Old binaries / version fences: `fixed here` (publisher and verifier now agree on the exact `MAX_INVENTORY_REPORT_BYTES` ceiling).
  4. Every path to the same invariant: `fixed here` (`main()` and programmatic callers of `write_inventory_reports` share `_validate_coherent_reports`, matching `load_verified_inventory_generation`).
  5. Concurrency, shutdown & cutoffs: `holds` (oversized writes abort before acquiring `_inventory_publish_lock`).
  6. Authority, identity & scope: `holds` (coherence, kind, summary, and linked-digest checks remain enforced).
  7. Fail closed at limits & unknown: `fixed here` (both writer and reader accept `== MAX_INVENTORY_REPORT_BYTES` and reject `MAX_INVENTORY_REPORT_BYTES + 1` with `ErrorCode.INTEGRITY_FAILURE`).
  8. What actually left & to whom: `fixed here` (zero temporary or final bytes hit disk when any of the 3 payloads exceeds the limit).
  9. The world outside the daemon: `holds` (existing on-disk files remain intact when a candidate write is oversized).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3269-3412` proves exact `limit` vs `limit - 1` parity on all 3 report filenames for both writer and reader, untouched non-existent directories, and byte-for-byte preservation of prior generation files).
  11. The document agrees with itself: `holds` (publisher/verifier contract symmetry restored).

### 5. Codex `R16-5` — Isolated `validate_json(scan_meta)` Oracle & `-Infinity` Coverage

- **Invariant:** Every validation guard in a multi-stage decoding pipeline must have a dedicated negative case that bypasses preceding stages and fails only when that guard executes.
- **Sibling sweep:** Audited JSON decoding and recursive JSON validation across `scripts/inventory_sp5_catalog.py` (`:1526-1550`) and `src/superbrain/domain/catalog/_license_evidence.py` (`:229-245`):
  - `parse_constant=_reject_json_constant` rejects non-standard tokens (`NaN`, `Infinity`, `-Infinity`) with `"corrupt or truncated inventory report: {name}"` (`scripts/inventory_sp5_catalog.py:1526-1533`).
  - Standard RFC 8259 numeric exponents that overflow IEEE-754 float range (such as `1e999` and `-1e999`) are legal JSON syntax ignored by `parse_constant`, so Python's `json.loads` decodes them to `float("inf")` / `float("-inf")` and `validate_json(scan_meta)` (`scripts/inventory_sp5_catalog.py:1546-1549`) independently catches them with `"invalid or unsafe scan_metadata in {name}"`.
  - Checked `summary` and `entries`: top-level summaries and `decisions_report` are strictly checked by `_strict_json_equal` / `_parse_inventory_entry_from_dict`, so no float overflow can slip through there either.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test oracle & read-time validation).
  2. Restore, rollback & migration: `holds` (no change to runtime code or O6 fixtures).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved across both decoder and metadata validators).
  4. Every path to the same invariant: `fixed here` (report loader tests now isolate both `parse_constant` and `validate_json(scan_meta)`, and manifest extractor tests `NaN` and `-Infinity`).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous decoding validation).
  6. Authority, identity & scope: `holds` (no change to scope checks).
  7. Fail closed at limits & unknown: `fixed here` (`-Infinity`, `1e999`, and `-1e999` fail closed with their exact stage-specific diagnostics).
  8. What actually left & to whom: `holds` (combined with `_serialize_report_bytes(..., allow_nan=False)` so non-finite floats cannot be written or loaded).
  9. The world outside the daemon: `holds` (verified with digest-synchronized tampered JSON on disk).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3149-3187` tests `NaN`, `Infinity`, `-Infinity`, isolated `1e999`/`-1e999`, and `1.25` positive twin).
  11. The document agrees with itself: `holds` (`validate_json(scan_meta)` behavior matches its documented failure diagnostic).

### 6. Codex `R16-6` — Report Filename in Entry Parse Error Diagnostics

- **Invariant:** Every per-report validation failure diagnostic emitted during multi-file generation verification must identify the specific report artifact whose payload was rejected.
- **Sibling sweep:** Audited every `BrainError` raised inside the per-file and cross-report verification stages of `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1508-1597`):
  - Per-file checks (`:1510-1556`) already included `{name}` in all messages (`missing`, `oversized`, `corrupt or truncated`, `invalid inventory object`, `schema_version`, keys, `catalog_kind`, `scan_metadata`, `generated_at`).
  - `_parse_inventory_entry_from_dict` (`:1409-1468`) previously omitted the filename; updated its signature to require `report_name: str`, updating both raises to `"invalid inventory entry object in {report_name}"` (`:1413`) and `"malformed inventory entry payload in {report_name}: {exc}"` (`:1466-1468`), and passed `"inventory_agency_agents_v1.json"` and `"inventory_local_skills_v1.json"` from `load_verified_inventory_generation` (`:1573-1588`).
  - Verified with `rg -n` that `_parse_inventory_entry_from_dict` has no other callers anywhere in `src/`, `scripts/`, or `tests/`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (error diagnostic precision).
  2. Restore, rollback & migration: `holds` (O6 verification unaffected).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved; diagnostic includes exact source report filename).
  4. Every path to the same invariant: `fixed here` (both agency agents and local skills entry loops supply `report_name`, covering wrong object type, key mismatch, host path, and `catalog_kind` mismatch).
  5. Concurrency, shutdown & cutoffs: `not applicable` (pure parsing step).
  6. Authority, identity & scope: `holds` (improves auditability by identifying which inventory report failed entry validation).
  7. Fail closed at limits & unknown: `fixed here` (entry validation still fails closed immediately with `ErrorCode.INTEGRITY_FAILURE`).
  8. What actually left & to whom: `holds` (static `{report_name}` filename + static domain error code, no raw input dump added beyond upstream validated `BrainError`).
  9. The world outside the daemon: `fixed here` (tampering either `inventory_agency_agents_v1.json` or `inventory_local_skills_v1.json` reports the exact tampered file).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3114-3123, 3430-3449` asserts full exact strings for both local and agency entry host-path tampering and agency wrong-object-type tampering).
  11. The document agrees with itself: `holds` (all per-report diagnostics now uniformly name the rejected report file).

### 7. Codex `R16-7` + Subagent `R16-4` — Serializer/Test Alignment & `r15-fix-note.md` Erratum

- **Invariant:** Review fix notes must strictly reflect implemented serializer flags, executed assertions, boundary test coverage, and whether cited receipt files live inside or outside the repository.
- **Sibling sweep:** Audited every claim flagged across `docs/reviews/2026-12-06-sp5-parallel-r15-fix-note.md`, `scripts/inventory_sp5_catalog.py`, and `tests/domain/test_sp5_catalog_import.py`:
  1. **`allow_nan=False` in `_serialize_report_bytes`:** Previously claimed at `r15-fix-note.md:109` (`allow_nan=False`) while `scripts/inventory_sp5_catalog.py` lacked it; now explicitly passed `allow_nan=False` in `json.dumps(...)` converting `ValueError` to `BrainError(ErrorCode.INTEGRITY_FAILURE, "non-standard float prohibited in serialized report")` (`scripts/inventory_sp5_catalog.py:1164-1168`) and verified via `_StubReport` on `float("nan")`, `float("inf")`, and `float("-inf")` (`tests/domain/test_sp5_catalog_import.py:3047-3051`).
  2. **`fenced-clean.sp6_public_export_eligible` assertion:** Previously claimed at `r15-fix-note.md:150` while only `asset-tilde-gpl` was asserted; added `assert fclean_e.sp6_public_export_eligible is True` (`tests/domain/test_sp5_catalog_import.py:2709`).
  3. **Filename in reload diagnostics:** `r15-fix-note.md:17, 117` claimed filenames in all four reload tamper checks when `exc_rl1` lacked the filename; closed in `_parse_inventory_entry_from_dict` (`scripts/inventory_sp5_catalog.py:1409-1468`) and verified on both `exc_rl1` (`tests/domain/test_sp5_catalog_import.py:3120-3123`) and `exc_ag_host`/`exc_ag_type` (`:3433-3449`).
  4. **`MAX_INVENTORY_REPORT_BYTES` boundary coverage:** `r15-fix-note.md:14` marked bounded reads `Fixed & tested` without an explicit size-limit test; closed in `test_r16_inventory_size_bounds_and_agency_entry_diagnostics` (`tests/domain/test_sp5_catalog_import.py:3259-3412`).
  5. **Out-of-repo gate receipt labeling:** Clarified that `r16-gate-receipt.txt` (referenced at `r15-fix-note.md:24`) and `r17-gate-receipt.txt` live in the out-of-repo scratch/review-bundle directory and are not committed repository paths.
  6. Checked R16 `r15-fix-note.md` historical lines (`:109`, `:150`, `:117`, `:14`, `:24`) against disk cleanly before recording this erratum (noting Codex `R16-7` cited `:105,115,150` approximately around section 4/5/6 claims, while exact lines in `r15-fix-note.md` are `:14, :17, :24, :109, :117, :150`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (documentation erratum & test/serializer parity).
  2. Restore, rollback & migration: `holds` (no change to O6 fixture outputs).
  3. Old binaries / version fences: `not applicable` (fix-note erratum & unit test alignment).
  4. Every path to the same invariant: `fixed here` (serializer, entry parser, and fixture tests now match every documented guarantee).
  5. Concurrency, shutdown & cutoffs: `not applicable` (documentation audit).
  6. Authority, identity & scope: `fixed here` (`fclean_e.sp6_public_export_eligible is True` now verified explicitly alongside `asset-tilde-gpl`).
  7. Fail closed at limits & unknown: `fixed here` (direct serializer non-finite float rejection now enforced and tested).
  8. What actually left & to whom: `fixed here` (`allow_nan=False` guarantees non-standard JSON floats cannot be emitted by `_serialize_report_bytes`).
  9. The world outside the daemon: `holds` (receipt provenance clearly separates external scratch artifacts from repository paths).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2709, 3047-3051, 3120-3123, 3259-3449`).
  11. The document agrees with itself: `fixed here` (all line spans in this note verified programmatically against current HEAD files before commit).
