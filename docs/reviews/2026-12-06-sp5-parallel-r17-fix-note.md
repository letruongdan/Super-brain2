# SP5 Parallel Work — Round 17 Remediation Fix Note

- **Target Commit:** Round 18 remediation commit on branch `sp5_parallel_work` (following R17 `031de2fa31228d5df2c1c23221fe61f4cfb771f0`)
- **Review Inputs Closed:** Codex CLI R17 (`R17-1` P2, `R17-2` P2, `R17-3`–`R17-5` P3) + Independent `research` subagent `b2c54dae` R17 review (`P3-1` matching `R17-4`, `P3-2` fix-note span)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (every finding includes a scenario-free single-sentence `Invariant`, complete `Sibling sweep`, and all 11 individual numbered lens rows `1..11`)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex `R17-1` | P2 | Replace `"<url>"` placeholder string with typed token stream `_strip_http_urls_to_stream` distinguishing `_TOK_URL`, `_TOK_WORD`, and `_TOK_PUNCT` so spaced prose slashes accept only `WORD / WORD` or `URL / URL` pairs | Fixed & tested |
| Codex `R17-2` | P2 | Replace separate `path.is_file()` + `path.open("rb")` with atomic `_read_bounded_regular_file` using `os.open` (`O_RDONLY` and platform `O_BINARY` / `O_NONBLOCK` / `O_NOFOLLOW`) + `os.fstat(fd)` (`S_ISDIR`/`S_ISREG`) + `os.fdopen(fd, "rb")` bounded `read(max_bytes + 1)` | Fixed & tested |
| Codex `R17-3` | P3 | Add exact-at-limit PASS and `limit - 1` FAIL assertions across both writer and reader independently for all 3 inventory reports | Fixed & tested |
| Codex `R17-4` + Subagent `P3-1` | P3 | Split `raw_ag_entries` / `raw_loc_entries` container checks and summary-mismatch diagnostics to identify exact `.json` report filenames | Fixed & tested |
| Codex `R17-5` + Subagent `P3-2` | P3 | Prevent arbitrary Python `ValueError` / duplicate-key echo in diagnostics, add non-echo sentinel tests, and record erratum for `r16-fix-note.md` (`:54, :114, :152`) | Fixed & documented |

---

## Pre-Commit Verification & Post-Commit Gate Protocol

- **Pre-commit sanity check observed after final code/test edit:**
  - `uv run --locked ruff check src tests scripts` -> **EXIT 0** (`All checks passed!`)
  - `uv run --locked mypy --no-incremental` -> **EXIT 0** (`Success: no issues found in 589 source files`)
  - `uv run --locked pytest -q tests/domain/test_sp5_catalog_import.py` -> **EXIT 0** (`36 passed in 8.77s`)
- **Post-commit Clean-Tree Gate Execution:** Immediately after committing these changes on `sp5_parallel_work`, the full 7-gate suite (`ruff`, un-scoped 589-file `mypy --no-incremental`, `lint-imports`, all 5 SP5 suites, full 5-dir pytest suite, O6 regen `--generated-at "2026-12-06T07:42:00Z"`, and `OVER_600` check) executes directly on the committed clean `HEAD` tree, recording matching `GIT_TREE_AT_GATE_START`, `GIT_TREE_AT_GATE_END`, and `HEAD^{tree}` into the out-of-repo review artifact `r18-gate-receipt.txt`.

---

## Detailed 3-Part Fix Notes

### 1. Codex `R17-1` — Typed Token Stream for Stripped URLs vs Prose Slash Separators

- **Invariant:** Replacing recognized URLs during lexical path screening must preserve token-kind boundaries without promoting stripped URLs into arbitrary word tokens adjacent to unrelated path delimiters.
- **Sibling sweep:** Audited `_strip_http_urls_to_stream` and `contains_host_path` (`src/superbrain/ports/_host_path.py:11-14, 69-171`) and every consumer inheriting `contains_host_path`:
  - `_strip_http_urls_to_stream` (`:69-128`) emits an empty string `""` marker for each stripped valid HTTP/HTTPS URL and single-character literal tokens otherwise (with NUL or any 1-char character remaining distinct from `""`).
  - `contains_host_path` (`:131-171`) checks `"file://"` / `"//"` on `lit_joined = "".join(tok if tok else "\n" for tok in stream)` (`:136-138`), precomputes `next_kind` in one `O(M)` reverse pass (`:140-148`), and tracks `prev_kind` in one `O(M)` forward pass (`:149-171`), accepting a space-flanked slash ONLY when `(prev_kind == _TOK_WORD and next_kind[k] == _TOK_WORD) or (prev_kind == _TOK_URL and next_kind[k] == _TOK_URL)` (`:161-165`).
  - Audited all sibling boundaries delegating to `contains_host_path`: `ProvenanceRecord.__post_init__` (`src/superbrain/ports/catalog_import.py:305-318`), `BundledResourceSpec.__post_init__` (`src/superbrain/ports/catalog_import.py:357-373`), `InventoryEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:142-198`), `DecisionNeededEntry.__post_init__` (`src/superbrain/domain/catalog/__init__.py:243-282`), `CatalogInventoryReport.__post_init__` (`src/superbrain/domain/catalog/__init__.py:315-332`), `DecisionsNeededReport.__post_init__` (`src/superbrain/domain/catalog/__init__.py:355-366`), `normalize_license_label` (`src/superbrain/domain/catalog/_license_evidence.py:248-269`), `_serialize_report_bytes` (`scripts/inventory_sp5_catalog.py:1160-1168`), and `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1574-1581`). Checked O6 fixtures (`docs/notes/sp5-fixtures/inventory_*_v1.json`) for spaced slash strings (`Apache-2.0 / MIT (conflict)`, `PROPOSED: Proprietary / Non-Commercial / ...`): all use word tokens on both sides and pass cleanly.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (stateless pure classifier).
  2. Restore, rollback & migration: `holds` (existing license conflict strings remain valid).
  3. Old binaries / version fences: `holds` (strict v1 report reload applies updated `contains_host_path`).
  4. Every path to the same invariant: `fixed here` (constructors, label normalizer, serializer, and verified reloader all call `contains_host_path`).
  5. Concurrency, shutdown & cutoffs: `holds` (one URL strip pass, one reverse token-kind pass, and one forward scan remain strictly `O(N)`).
  6. Authority, identity & scope: `holds` (`ProvenanceRecord` classifies mixed URL + path strings as `ErrorCode.UNSAFE_PATH`).
  7. Fail closed at limits & unknown: `fixed here` (`_TOK_URL / _TOK_WORD`, `_TOK_PUNCT / _TOK_WORD`, NUL-separated paths, and double slashes fail closed).
  8. What actually left & to whom: `fixed here` (adjacent host paths after space-separated URLs fail closed before entering reports or provenance).
  9. The world outside the daemon: `fixed here` (handles mixed URL + space-prefixed POSIX paths, IPv6/port URLs, and multi-URL prose consistently).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:2877-2914, 2965-2966, 3065-3126, 3213-3220` verifies negative URL+path combinations through constructors and reload plus `_StubReport`/reload positive twins).
  11. The document agrees with itself: `holds` (matches SP5 Stream B portable metadata hygiene requirements).

### 2. Codex `R17-2` — Atomic Descriptor Open & `os.fstat(fd)` Regular-File Verification

- **Invariant:** Every bounded read of an untrusted file must open the target descriptor once, verify its file type on that opened descriptor, and read up to the size cap without re-resolving the pathname between checks.
- **Sibling sweep:** Audited file-opening paths in `scripts/inventory_sp5_catalog.py`:
  - Added `_read_bounded_regular_file` (`scripts/inventory_sp5_catalog.py:1497-1532`): opens `path` once with `os.open(path, flags)` using `os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)`, maps missing/directory errors (`FileNotFoundError`, `IsADirectoryError`, and Windows `PermissionError` when `path.is_dir()`) to `missing inventory report: {report_name}`, verifies `os.fstat(fd)` on the open descriptor (`S_ISDIR` -> `missing`, non-`S_ISREG` -> `corrupt or truncated`), wraps `fd` via `os.fdopen(fd, "rb")` reading strictly at most `max_bytes + 1` bytes, closes `fd` unconditionally in `finally` on pre-`fdopen` failures, and rejects `len(raw) > max_bytes` (`oversized inventory report: {report_name}`).
  - Updated `load_verified_inventory_generation` (`:1554-1565`) to call `_read_bounded_regular_file(path, max_bytes=MAX_INVENTORY_REPORT_BYTES, report_name=name)` under `_inventory_publish_lock`, eliminating `path.is_file()` and `path.open()`.
  - Checked `verify_inventory_generation` (`:1641-1643`): delegates directly to `load_verified_inventory_generation`. Note: POSIX-specific `O_NONBLOCK`/`O_NOFOLLOW` flags are applied whenever exported by `os`, while the current Windows test host verifies flag computation and exercises the `S_IFIFO` non-regular descriptor rejection + lock release via `os.fstat` monkeypatching.
- **Lens table:**
  1. Crash between durable steps: `holds` (read-only verification leaves published files untouched and releases `_inventory_publish_lock` on failure).
  2. Restore, rollback & migration: `holds` (regular v1 report files load identically).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved across missing, directory, non-regular, symlink/ELOOP, OSError, and over-limit cases).
  4. Every path to the same invariant: `fixed here` (`verify_inventory_generation` and `load_verified_inventory_generation` share `_read_bounded_regular_file`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`O_NONBLOCK` avoids blocking `os.open` on POSIX FIFOs under `_inventory_publish_lock`, and `handle.read(max_bytes + 1)` bounds read work).
  6. Authority, identity & scope: `holds` (`O_NOFOLLOW` refuses terminal symlink swaps where supported by OS).
  7. Fail closed at limits & unknown: `fixed here` (non-regular `S_IFIFO`/`S_IFCHR` descriptors, directories, missing targets, `OSError`, and over-cap files all fail closed with `fd` closed).
  8. What actually left & to whom: `holds` (read-only path).
  9. The world outside the daemon: `fixed here` (external type swaps between existence check and read cannot pass `os.fstat(fd)` after a single `os.open`).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3329-3394, 3508-3533, 3646-3652` spies `os.open` flags + `os.fdopen` `read(limit + 1)`, forbids `Path.is_file`/`Path.open`/`Path.read_bytes`, exercises `S_IFIFO` fd-close + lock-release, and checks directory rejection).
  11. The document agrees with itself: `holds` (explicitly notes OS scope of POSIX flags vs Windows host test coverage).

### 3. Codex `R17-3` — Exact-Threshold Acceptance & Off-by-One Rejection Across All 3 Reports

- **Invariant:** Every bounded artifact class must have both exact-threshold acceptance and one-byte-over rejection verified independently on writer and reader sides.
- **Sibling sweep:** Audited size-limit tests in `tests/domain/test_sp5_catalog_import.py:3306-3507`:
  - **Decisions largest** (`:3315-3434`): `MAX_INVENTORY_REPORT_BYTES = dec_len` passes both `load_verified_inventory_generation` (`:3389`) and `write_inventory_reports` (`:3403`); `dec_len - 1` fails both reader (`:3410-3414`) and writer (`:3420, 3424-3434`).
  - **Agency largest** (`:3459-3480`): `MAX_INVENTORY_REPORT_BYTES = ag_max_len` passes both `write_inventory_reports` (`:3466`) and `load_verified_inventory_generation` (`:3467`); `ag_max_len - 1` fails both reader (`:3470-3474`) and writer (`:3475-3478`) while preserving prior bytes on disk (`:3479-3480`).
  - **Local largest** (`:3482-3506`): `MAX_INVENTORY_REPORT_BYTES = pad_loc_len` passes both `write_inventory_reports` (`:3492`) and `load_verified_inventory_generation` (`:3493`); `pad_loc_len - 1` fails both reader (`:3496-3500`) and writer (`:3501-3504`) while preserving prior bytes on disk (`:3505-3506`).
- **Lens table:**
  1. Crash between durable steps: `holds` (writer rejections preserve pre-existing files byte-for-byte and leave non-existent dirs uncreated).
  2. Restore, rollback & migration: `holds` (prior on-disk generations remain readable after rejected writes).
  3. Old binaries / version fences: `holds` (exact parity verified on v1 serialized reports).
  4. Every path to the same invariant: `fixed here` (both publisher and verifier verified across all 3 report filenames).
  5. Concurrency, shutdown & cutoffs: `holds` (exact read cap `limit + 1` asserted via `os.fdopen` spy).
  6. Authority, identity & scope: `holds` (no change to coherence or digest checks).
  7. Fail closed at limits & unknown: `fixed here` (`cap` passes and `cap - 1` fails closed with `oversized inventory report: <filename>` across all 3 filenames on both sides).
  8. What actually left & to whom: `holds` (no bytes written when over limit).
  9. The world outside the daemon: `holds` (prior generation files verified byte-identical after rejected overwrites).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3315-3506`).
  11. The document agrees with itself: `fixed here` (`r17-fix-note.md` erratum corrects `r16-fix-note.md:114`).

### 4. Codex `R17-4` + Subagent `P3-1` — Exact Filename in Container & Summary Diagnostics

- **Invariant:** Every per-report schema or summary validation failure raised during multi-file generation loading must name the rejected report file.
- **Sibling sweep:** Audited every remaining generic error in `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1602-1638`):
  - Split `raw_ag_entries` and `raw_loc_entries` type checks (`:1602-1611`) to raise `"invalid inventory entries list in inventory_agency_agents_v1.json"` and `"invalid inventory entries list in inventory_local_skills_v1.json"`.
  - Updated summary divergence errors (`:1628-1633`) to `"summary diverges from entries in inventory_agency_agents_v1.json"` and `"summary diverges from entries in inventory_local_skills_v1.json"`.
  - Checked cross-report checks (`:1593-1594` `inconsistent generated_at across inventory reports` and `:1636-1637` `decisions report fails derivation or schema verification`): multi-file / decisions checks already accurate. Checked existing `tests/` with `rg -n` for old strings: no callers depended on the un-named strings.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (read-side validation diagnostic).
  2. Restore, rollback & migration: `holds` (valid reports unaffected).
  3. Old binaries / version fences: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved).
  4. Every path to the same invariant: `fixed here` (entries list type check, entry parser, and summary divergence check all name the exact `.json` report).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous validation).
  6. Authority, identity & scope: `holds` (exact report identity surfaced on corruption).
  7. Fail closed at limits & unknown: `fixed here` (non-list `"entries"` in either file fails closed immediately).
  8. What actually left & to whom: `holds` (static filename strings only).
  9. The world outside the daemon: `fixed here` (tampered container/summary on disk identifies the tampered file).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3621-3643` tests `None`, `{}`, `"not-a-list"` in `entries` and summary mismatch on both reports).
  11. The document agrees with itself: `holds` (diagnostic behavior matches per-report identification invariant).

### 5. Codex `R17-5` + Subagent `P3-2` — Static Error Diagnostics & `r16-fix-note.md` Erratum

- **Invariant:** Public validation errors and fix-note documentation must prevent raw untrusted input values from leaking into diagnostics and keep cited line spans and coverage claims exact.
- **Sibling sweep:** Audited all error-formatting sites in `_parse_inventory_entry_from_dict` and `_make_no_duplicate_pairs_hook` (`scripts/inventory_sp5_catalog.py:1410-1495`) plus `docs/reviews/2026-12-06-sp5-parallel-r16-fix-note.md`:
  - `_parse_inventory_entry_from_dict` (`:1466-1473`) now catches validated `BrainError` separately from `(KeyError, TypeError, ValueError)`, emitting static `"malformed inventory entry payload in {report_name}: invalid entry field"` for Python `Enum`/`ValueError`/`TypeError`/`KeyError` failures instead of interpolating `{exc}` (`row["catalog_kind"]`, `row["internal_import_right"]`, etc.). Updated cross-kind mismatch (`:1463-1464`) to `BrainError(ErrorCode.INVALID_INPUT, "entry catalog_kind mismatch")`.
  - `_make_no_duplicate_pairs_hook(report_name)` (`:1485-1494`) emits static `"duplicate JSON key in {report_name}"` instead of `f"duplicate JSON key: {k!r}"`, eliminating raw JSON key reflection while keeping existing `"duplicate JSON key"` test match at `tests/domain/test_sp5_catalog_import.py:2507`.
  - **Erratum for `r16-fix-note.md`:**
    - `r16-fix-note.md:54`: `tests/domain/test_sp5_catalog_import.py:2866-2899` omitted the closing `assert exc_sp.value.code is ErrorCode.UNSAFE_PATH, bare_root` on line `:2900` (now shifted to `:2867-2913` in current HEAD).
    - `r16-fix-note.md:114`: cited `:3269-3412` as covering exact `limit` vs `limit - 1` parity across all 3 filenames on both writer and reader, whereas R17 covered writer exact-limit only for decisions and reader exact-limit for decisions and local (closed in R18 at `:3315-3506`).
    - `r16-fix-note.md:152` (Section 6 Lens #8): described entry diagnostics as static filename + static domain error code while `(KeyError, TypeError, ValueError)` previously interpolated `{exc}` (closed in R18 above and tested with non-echo sentinels at `:3588-3619`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (error formatting & doc erratum).
  2. Restore, rollback & migration: `holds` (existing domain `BrainError` codes preserved).
  3. Old binaries / version fences: `not applicable` (diagnostic sanitization & doc fix).
  4. Every path to the same invariant: `fixed here` (all entry parse failures and duplicate JSON key errors now avoid raw untrusted string interpolation).
  5. Concurrency, shutdown & cutoffs: `not applicable` (synchronous error handling).
  6. Authority, identity & scope: `holds` (`ErrorCode.INTEGRITY_FAILURE` preserved).
  7. Fail closed at limits & unknown: `fixed here` (unknown enum values and duplicate keys fail closed cleanly).
  8. What actually left & to whom: `fixed here` (sentinel invalid enum values and duplicate key strings no longer appear in raised exception messages).
  9. The world outside the daemon: `fixed here` (tampered external JSON cannot smuggle arbitrary field/key text into diagnostics).
  10. Evidence & oracles: `fixed here` (`tests/domain/test_sp5_catalog_import.py:3588-3619` asserts static messages and absence of `"SENTINEL_SECRET_ENUM_99"` / `"SENTINEL_SECRET_DUP_KEY"`).
  11. The document agrees with itself: `fixed here` (`r16-fix-note.md` inaccuracies corrected in this erratum and all citations in this R17 note verified against disk).
