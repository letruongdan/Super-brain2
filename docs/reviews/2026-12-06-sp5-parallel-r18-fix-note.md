# SP5 Parallel Work — Round 18 Remediation Fix Note

- **Target Commit:** Round 19 remediation commit on branch `sp5_parallel_work` (following R18 `e874b0687db1e872c839331a9b99d2c694c87e5a`)
- **Review Inputs Closed:** Codex CLI R18 (`R18-1` P2, `R18-2`–`R18-4` P3) + Independent `research` subagent `361c0472` R18 review (`Finding 1` P2 matching `R18-1`, `Finding 2` P3 span drift, plus newline-slash observation)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex `R18-1` + Subagent `Finding 1` | P2 | Save `orig_is_file` and `orig_path_open` before patching `Path` in test spy, delegate non-report paths safely without recursion, and exercise the POSIX lock `.open("a+b")`/`.is_file()` path | Fixed & tested |
| Codex `R18-2` | P3 | Suppress raw `__cause__` / `__context__` value and path leaks using `from None` in `_require_enum`, `_parse_inventory_entry_from_dict`, `_read_bounded_regular_file`, and report JSON decoding, verified via `traceback.format_exception` assertions | Fixed & tested |
| Codex `R18-3` | P3 | Replace buffered `os.fdopen(fd, "rb")` with direct kernel `os.read(fd, cap_plus_one - total)` loop in `_read_bounded_regular_file`, proving raw descriptor read bounds past 8 KiB (`cap = 100`, `8191`) | Fixed & tested |
| Codex `R18-4` | P3 | Include `inventory_decisions_needed_v1.json` in the decisions derivation/schema mismatch diagnostic and test tampered decision counts/digests | Fixed & tested |
| Subagent `Finding 2` + newline observation | P3 | Restrict prose `" / "` separators in `_host_path.py` to horizontal spaces (`" "`, `"\t"`), treating newlines as punctuation, and record exact `r17-fix-note.md` erratum (`:39`, `:50`, `:57`) | Fixed & documented |

---

## Pre-Commit Verification & Post-Commit Gate Protocol

- **Pre-commit sanity check observed after final code/test edit:**
  - `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
  - `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 589 source files`)
  - `uv run --locked pytest -q tests/domain/test_sp5_catalog_import.py` -> **EXIT 0** (`36 passed in 14.44s`)
- **Post-commit Clean-Tree Gate Execution:** Immediately after committing these changes on `sp5_parallel_work`, the full 7-gate suite (`ruff`, un-scoped 589-file `mypy --no-incremental`, `lint-imports`, all 5 SP5 suites, full 5-dir pytest suite, O6 regen `--generated-at "2026-12-06T07:42:00Z"`, and `OVER_600` check) executes directly on the committed clean `HEAD` tree, recording matching `GIT_TREE_AT_GATE_START`, `GIT_TREE_AT_GATE_END`, and `HEAD^{tree}` into the out-of-repo review artifact `r19-gate-receipt.txt`.

---

## Detailed 3-Part Fix Notes

### 1. Codex `R18-1` + Subagent `Finding 1` — Non-Recursive Test Spy Delegation

- **Invariant:** A test double replacing a method on a shared class must delegate unrelated calls to the original pre-patch callable rather than re-entering the patched attribute.
- **Sibling sweep:** Audited every monkeypatch inside `tests/domain/test_sp5_catalog_import.py`:
  - Saved `orig_is_file = Path.is_file` and `orig_path_open = Path.open` before `monkeypatch.context()` (`:3341-3342`) alongside `orig_os_open`, `orig_os_read`, and `orig_os_close` (`:3338-3340`).
  - `_forbid_is_file` (`:3365-3368`) now calls `orig_is_file(self)` for non-report paths, and `_forbid_path_open` (`:3370-3373`) now calls `orig_path_open(self, *args, **kwargs)` for non-report paths so `_inventory_publish_lock` (`scripts/inventory_sp5_catalog.py:1254`) cannot recurse on POSIX `lock_file.open("a+b")`.
  - Exercised non-report `.open("a+b")` / `.is_file()` delegation AND report `AssertionError` trigger directly inside `monkeypatch.context()` (`tests/domain/test_sp5_catalog_import.py:3385-3392`).
  - Checked all other monkeypatches in `tests/domain/test_sp5_catalog_import.py` (`_measure_oversized_raw_read` `:3515-3547` and `_fifo_fstat` / `_spy_close` `:3565-3575`): all capture `orig_*` prior to patching.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test spy lifecycle).
  2. Restore, rollback & migration: `holds` (production code unchanged by this item).
  3. Old binaries / version fences: `not applicable` (test harness helper).
  4. Every path to the same invariant: `fixed here` (all `Path` and `os` spies now save pre-patch callables and cover both Windows and POSIX branches).
  5. Concurrency, shutdown & cutoffs: `fixed here` (prevents `RecursionError` under `_inventory_publish_lock` on POSIX lock-file open).
  6. Authority, identity & scope: `holds` (spy still fails fast with `AssertionError` if any `*_v1.json` path touches `Path.is_file`, `Path.open`, or `Path.read_bytes`).
  7. Fail closed at limits & unknown: `fixed here` (non-report paths delegate accurately via `orig_is_file`/`orig_path_open` without hardcoded `True`).
  8. What actually left & to whom: `not applicable` (in-memory test spy).
  9. The world outside the daemon: `fixed here` (POSIX lock-file `open("a+b")` path verified non-recursive).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3332-3398` proves non-report delegation, `AssertionError` on report `.open()`, `os.open` flags, and raw `os.read` byte totals).
  11. The document agrees with itself: `holds` (closes R18 test defect cleanly without overclaiming native Linux kernel FIFO execution on Windows host).

### 2. Codex `R18-2` — Traceback Chain Suppression (`from None`) Against Input/Path Leakage

- **Invariant:** Exception conversions on untrusted data or OS paths must suppress raw underlying cause objects from formatted tracebacks whenever non-static values or filenames appear in those inner exceptions.
- **Sibling sweep:** Audited every exception conversion across the SP5 catalog import/reload boundaries:
  - `src/superbrain/ports/catalog_import.py::_require_enum` (`:119-125`): changed `raise _invalid() from err` -> `raise _invalid() from None` so `LicenseInfo.from_dict`, `CatalogInventoryReport`, and direct entry parsers never expose raw rejected enum strings in `__cause__` / tracebacks.
  - `scripts/inventory_sp5_catalog.py::_parse_inventory_entry_from_dict` (`:1466-1473`): changed both `except BrainError as exc:` and `except (KeyError, TypeError, ValueError):` handlers to `raise ... from None`.
  - `scripts/inventory_sp5_catalog.py::_read_bounded_regular_file` (`:1497-1536`): used `from None` on `FileNotFoundError`, `IsADirectoryError`, and `OSError` handlers, keeping `os.close(fd)` unconditional in `finally` (`:1533`).
  - `scripts/inventory_sp5_catalog.py::load_verified_inventory_generation` (`:1562-1571`): used `from None` on JSON decoding errors; checked `validate_json` (`:1584-1587`) and `parse_iso_utc` (`:1591-1594`) which raise static `BrainError`s only. Checked `tests/` with `rg -n` for `__cause__` / `format_exception` assertions: no existing tests rely on `__cause__` on these catalog helpers.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (error-handling chain suppression).
  2. Restore, rollback & migration: `holds` (existing `ErrorCode.INVALID_INPUT` / `ErrorCode.INTEGRITY_FAILURE` codes and messages preserved).
  3. Old binaries / version fences: `holds` (uniform failure codes across all error paths).
  4. Every path to the same invariant: `fixed here` (direct enum conversions, `LicenseInfo.from_dict` on skill & bundled resources, JSON decode, and OS file open/read errors all suppress inner exception chains).
  5. Concurrency, shutdown & cutoffs: `holds` (descriptor close and lock release remain deterministic).
  6. Authority, identity & scope: `holds` (static `{report_name}` and domain error codes remain visible for forensics without leaking raw inputs).
  7. Fail closed at limits & unknown: `fixed here` (invalid enums, keys, duplicate keys, missing files, and OS errors fail closed cleanly).
  8. What actually left & to whom: `fixed here` (formatted tracebacks exclude both raw rejected enum values and OS file-system directory paths).
  9. The world outside the daemon: `fixed here` (missing or corrupt external files no longer attach OS `OSError` filename attributes to `BrainError.__cause__`).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3639-3676, 3719-3726` inspects full `traceback.format_exception(...)` across entry enums, `skill_license`, `bundled_resources[0].license_info`, duplicate keys, and missing-report directory paths).
  11. The document agrees with itself: `holds` (traceback behavior now matches the static non-leakage invariant).

### 3. Codex `R18-3` — Direct Kernel Descriptor `os.read` Bounding

- **Invariant:** A raw byte limit intended to cap kernel I/O on an open descriptor must read unbuffered directly from that descriptor rather than wrapping it in a buffered stream that may read ahead past the limit.
- **Sibling sweep:** Audited `_read_bounded_regular_file` in `scripts/inventory_sp5_catalog.py:1497-1536` and its caller `load_verified_inventory_generation` (`:1558-1561`):
  - Removed `os.fdopen(fd, "rb")` buffered reading in `_read_bounded_regular_file`; replaced with a direct bounded loop (`:1519-1527`) reading `os.read(fd, cap_plus_one - total)` up to `cap_plus_one = max_bytes + 1`, with unconditional `os.close(fd)` in `finally` (`:1532-1533`).
  - Audited `os.fdopen` remaining uses in `scripts/inventory_sp5_catalog.py`: only `write_inventory_reports` (`:1377`), which writes pre-validated exact-size bytes and needs no read cap.
- **Lens table:**
  1. Crash between durable steps: `holds` (read-only descriptor loop with unconditional `finally: os.close(fd)`).
  2. Restore, rollback & migration: `holds` (existing valid reports load byte-for-byte identically).
  3. Old binaries / version fences: `holds` (exact `ErrorCode.INTEGRITY_FAILURE` preserved at `total > max_bytes`).
  4. Every path to the same invariant: `fixed here` (every verified report read goes through `_read_bounded_regular_file`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (strictly at most `max_bytes + 1` bytes are ever requested from `os.read(fd, ...)` under `_inventory_publish_lock`).
  6. Authority, identity & scope: `holds` (single `os.open` + `os.fstat(fd)` preserved).
  7. Fail closed at limits & unknown: `fixed here` (`total > max_bytes` fails closed before `.decode("utf-8")` or `json.loads`).
  8. What actually left & to whom: `holds` (no change to outbound payload).
  9. The world outside the daemon: `fixed here` (even if an external file exceeds both the configured limit and Python's 8 KiB default buffer size, `os.read` stops at exactly `cap + 1` bytes).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3332-3398, 3489-3557` spies directly on `os.open`/`os.read`/`os.close` and proves exact `cap + 1` kernel bytes read on >16 KiB reports at both `cap = 100` (`101` bytes) and `cap = 8191` (`8192` bytes)).
  11. The document agrees with itself: `holds` (document and spy now measure identical unbuffered `os.read` layer).

### 4. Codex `R18-4` — Filename in `inventory_decisions_needed_v1.json` Verification Error

- **Invariant:** Every per-report schema or cross-check error attributable to one published file must explicitly identify that filename.
- **Sibling sweep:** Audited every remaining message inside `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1558-1647`):
  - Updated line `:1643-1646` from `"decisions report fails derivation or schema verification"` to `"decisions report fails derivation or schema verification in inventory_decisions_needed_v1.json"`.
  - Confirmed all per-file checks (`:1569-1594`), `entries` container checks (`:1608-1617`), entry item checks (`:1618-1633`), and summary checks (`:1634-1639`) already name their exact `.json` report file, while `:1599-1600` (`inconsistent generated_at across inventory reports`) intentionally covers multi-file timestamp skew.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (read-side diagnostic message).
  2. Restore, rollback & migration: `holds` (no change to report format or O6 outputs).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved).
  4. Every path to the same invariant: `fixed here` (decisions report failure diagnostic now matches agency and local per-file naming conventions).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous check).
  6. Authority, identity & scope: `holds` (identifies tampered decisions report cleanly).
  7. Fail closed at limits & unknown: `fixed here` (altered `total_decision_items` or `source_report_digests` fails closed with `INTEGRITY_FAILURE`).
  8. What actually left & to whom: `holds` (static filename string only).
  9. The world outside the daemon: `fixed here` (on-disk tampering of `inventory_decisions_needed_v1.json` identifies that file).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3702-3716` mutates `total_decision_items` and `source_report_digests` in `inventory_decisions_needed_v1.json` and asserts exact message).
  11. The document agrees with itself: `holds` (aligns all single-report verification errors under one naming convention).

### 5. Subagent `Finding 2` & Newline-Slash Delimiter — Horizontal Whitespace Rule & `r17-fix-note.md` Erratum

- **Invariant:** Prose separator concessions must accept only horizontal inline whitespace rather than line breaks, and fix-note citations must stay synchronized with final committed lines.
- **Sibling sweep:**
  - Updated `src/superbrain/ports/_host_path.py:144-171`: `next_kind` (`:145-148`) and `prev_kind` (`:167-170`) now treat any character outside `(" ", "\t")` as non-ignorable (`_TOK_WORD` or `_TOK_PUNCT`), and `prev_ws` / `next_ws` (`:159-160`) accept only `" "` or `"\t"`, closing `"a\n/ etc/passwd"` and `"a\n / etc/passwd"` while keeping `"Apache-2.0 / MIT (conflict)"`, `"GPL-3.0+ / MIT"`, dual-URL prose, and all O6 strings valid.
  - **Erratum for `r17-fix-note.md`:**
    - `r17-fix-note.md:39`: `_serialize_report_bytes` sat at `scripts/inventory_sp5_catalog.py:1161-1169` in R18 (cited `:1160-1168`, 1-line shift from `import stat` at `:13`), and `scan_meta` validation sat at `:1581-1587` in R18 (`:1574-1581` was from R17 before `_read_bounded_regular_file` shift).
    - `r17-fix-note.md:50`: cited `tests/domain/test_sp5_catalog_import.py:2877-2914, 2965-2966, 3065-3126, 3213-3220`, whereas closing lines were `:2913` (`:2914` blank) and `:3221` (closing `)` of `tamper_url_path`).
    - `r17-fix-note.md:57`: described `os.fdopen(fd, "rb")` buffered reads; superseded by raw `os.read(fd, cap_plus_one - total)` loop in Section 3 above (`scripts/inventory_sp5_catalog.py:1497-1536`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (lexical separator refinement & doc erratum).
  2. Restore, rollback & migration: `holds` (existing O6 fixtures reproduce identically).
  3. Old binaries / version fences: `holds` (strict v1 report checks reject newline-separated slashes on reload).
  4. Every path to the same invariant: `fixed here` (all `contains_host_path` callers share horizontal-only whitespace rule).
  5. Concurrency, shutdown & cutoffs: `holds` (O(N) complexity unchanged).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` retains `UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (`\n`, `\r`, and other vertical whitespace next to `/` now fail closed cleanly).
  8. What actually left & to whom: `fixed here` (multiline strings embedding `/ etc/passwd` after a newline cannot slip into reports).
  9. The world outside the daemon: `fixed here` (closes multi-line path injection in free-form metadata).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2900-2904` tests `"a\n/ etc/passwd"` and `"a\n / etc/passwd"`).
  11. The document agrees with itself: `fixed here` (`r17-fix-note.md` line/mechanism shifts recorded accurately and all R18 spans programmatically verified before commit).
