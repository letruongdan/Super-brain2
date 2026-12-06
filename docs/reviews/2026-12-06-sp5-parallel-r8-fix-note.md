# SP5 Parallel Work — Round 8 Remediation Fix Note

- **Target Commit:** Round 9 remediation commit on `sp5_parallel_work` (following R8 `2ae43af4b9aa13146d38c7bc38322adbe3808bad`)
- **Review Inputs Closed:** Independent `research` subagent `f76f096e` R8 review (`R8-1`, P2) + full-suite concurrency self-catch (`R8-2`, `_inventory_publish_lock`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 individual lens rows)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| R8-1 | P2 | Unified CommonMark §2.2/§4.5/§4.6/§5 container stack with exact `(pos, col, virt)` tab-stop tracking in `_markdown_fence.py` | Fixed & tested |
| R8-2 | Self-Caught | Windows kernel-atomic exclusive `CreateFileW` (`dwShareMode=0`, `FILE_FLAG_DELETE_ON_CLOSE`) in `_inventory_publish_lock` eliminating NTFS `STATUS_DELETE_PENDING` `PermissionError` race | Fixed & stress-tested |

---

## Detailed 3-Part Fix Note

### 1. R8-1 — Exact Tab-Stop Column Preservation Across CommonMark Container Prefixes

- **Invariant:** Stripping container markers (blockquotes and list items) must preserve the exact 0-based physical line column offset and any remaining virtual spaces of partially consumed tabs so every downstream tab-stop expansion and container continuation check evaluates at true line coordinates.
- **Sibling sweep:** Audited every Markdown stripping, license parsing, scanner, and importer caller in Stream B:
  1. `src/superbrain/domain/catalog/_markdown_fence.py`: Replaced the ad-hoc `_peel_blockquotes` + separate `list_indents` helpers (which dropped consumed columns and diverged across fence close, HTML comment exit, and normal line opening) with one unified CommonMark container-stack parser (`_measure_indent`, `_advance_cols`, `_match_containers`, and `strip_markdown_fenced_blocks`). All three loops (fence close, HTML block exit, normal container matching and opening) advance a single `(pos, col, virt)` physical cursor and support arbitrary interleaved/nested blockquote + list containers, ordered list paragraph interruption, blank-line rules, and CommonMark §4.6 HTML block Types 1–6 while retaining the fail-closed fence info-string rule (`open_m.group(1)[0] not in open_m.group(2)`).
  2. `src/superbrain/domain/catalog/_license_evidence.py`: Audited `extract_spdx_headers(..., is_markdown=True)` (`:292-303`) and `extract_license_file_labels` (`:393+`) — both delegate to `strip_markdown_fenced_blocks`; plain non-Markdown manifests/notices do not invoke fence stripping.
  3. `scripts/inventory_sp5_catalog.py` & `src/superbrain/domain/catalog/import_validator.py`: Verified scanner `_detect_skill_license` and importer `reconcile_bundle_license_bytes` both consume `extract_spdx_headers` / `extract_license_file_labels` identically (no separate Markdown fence scanner exists anywhere in `src/` or `scripts/`).
  4. `docs/design/sp5-b-license-import-inventory.md`: Checked Stream B design specification; the Markdown inert scanning contract already specifies CommonMark fenced-block stripping without contradicting container/tab rules (`holds`).
  5. Differential verification: Cross-checked `strip_markdown_fenced_blocks` against `markdown_it.MarkdownIt("commonmark")` across 53 targeted blockquote/tab/list/HTML edge cases plus 15,000 randomized multi-container documents (`0` mismatches on Types 1–6 / container / tab rules).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure in-memory byte/text function with no persistent state or multi-step writes).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs for all 448 agency and 190 local skills re-run identically with 0 fixture diff).
  3. Old binaries / version fences: `not applicable` (`strip_markdown_fenced_blocks` has no serialized on-disk format; `v1` JSON schemas unchanged).
  4. Every path to the same invariant: `fixed here` (unified `_match_containers`, `_measure_indent`, and `_advance_cols` handle fence close, HTML block exit, blockquote nesting, and list indent stacks through one `(pos, col, virt)` coordinate model, shared by scanner and importer).
  5. Concurrency, shutdown & cutoffs: `holds` (pure stateless loop bounded linearly in line count and characters, zero shared mutable state, regex patterns are linear without nested quantifiers).
  6. Authority, identity & scope: `holds` (only stripped non-fenced content can supply permissive or copyleft SPDX signals; scanner and importer retain server-assigned evidence sources).
  7. Fail closed at limits & unknown: `fixed here` (`> \t<!--` / `> ```\n> \t``` ` / `>\t>\t  ```sh` / `> -\t  ```sh` / `10.\n\n    ```sh` / `<pre>\n```sh\n</pre>` now terminate or reject fake fences accurately so real copyleft `GPL-3.0` labels are preserved, while fenced MIT examples inside valid tab-indented blockquote fences stay stripped to `UNKNOWN`).
  8. What actually left & to whom: `holds` (SP6 import validation rejects `MIT`-claiming candidates containing real post-blockquote copyleft outside `> \t<!-- ... -->` with `restricted_or_proprietary_license` and `license_metadata_contradicts_bytes`).
  9. The world outside the daemon: `holds` (adversarial whitespace combinations of spaces, tabs, partial tabs, and nested blockquotes/lists cannot smuggle permissive or mask copyleft license text across untrusted `SKILL.md` / `LICENSE.md` bytes).
  10. Evidence & oracles: `fixed here` (`test_r8_commonmark_blockquote_tab_columns_and_nested_containers` in `tests/domain/test_sp5_catalog_import.py` verifies all 11 positive fenced-MIT twins, all 9 negative unprotected-GPL twins, and `validate_import_candidate` importer parity, plus 15,053 differential probe cases against `markdown-it-py`).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` aligns with CommonMark container/tab-stop fence stripping).

---

### 2. R8-2 (Self-Caught) — Windows Atomic Exclusive Delete-on-Close Lock in `_inventory_publish_lock`

- **Invariant:** Cross-process directory serialization must acquire exclusivity and bind lock-file removal to lock release as one atomic OS operation so concurrent readers or writers never observe a delete-pending handle (`PermissionError`) or lock disjoint inodes across cleanup.
- **Sibling sweep:** Audited every lock path and caller:
  1. `scripts/inventory_sp5_catalog.py:1124-1198` (`_inventory_publish_lock`, `win32` branch): Replaced `msvcrt.locking` + post-close `lock_file.unlink()` with stdlib `ctypes` `kernel32.CreateFileW` (`GENERIC_READ | GENERIC_WRITE`, `dwShareMode=0` exclusive, `OPEN_ALWAYS`, `FILE_ATTRIBUTE_NORMAL | FILE_FLAG_DELETE_ON_CLOSE`) and `finally: k32.CloseHandle(win_handle)` (with long-path `\\?\` prefix for `len >= 248`, retrying on `ERROR_SHARING_VIOLATION` (`32`) and bounded transient `ERROR_ACCESS_DENIED` (`5`) during `CloseHandle` teardown while raising `WinError` on real ACL failures). Kernel closes and removes `.inventory_sp5_catalog.lock` atomically when the last exclusive handle closes — including after normal exit or hard process termination.
  2. `scripts/inventory_sp5_catalog.py` (POSIX branch): Verified `fcntl.flock(..., LOCK_EX)` + inode identity verification (`os.fstat` vs `os.stat` loop) unlinks `lock_file` *while still holding* `LOCK_EX` before unlock/close, preserving single-inode exclusion without windows where another waiter sees a stale unlinked handle.
  3. Callers & lock definitions repo-wide: Searched `scripts/inventory_sp5_catalog.py`, `src/`, and `tests/domain/test_sp5_*.py` for file locks; only `write_inventory_reports` and `load_verified_inventory_generation` use `_inventory_publish_lock`, and no other lock files or `msvcrt.locking` calls exist in SP5 (`JevSelectionPolicyEngine` uses in-memory `threading.Lock` + transaction stores).
  4. `docs/design/sp5-b-license-import-inventory.md` §4: Verified the lock contract (`resolved_output_dir / ".inventory_sp5_catalog.lock"` independent of `TEMP`/`TMP`, with cleanup) holds cleanly.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (process kill closes Win32 handle automatically and triggers `FILE_FLAG_DELETE_ON_CLOSE` removal without leaving stale orphan lock files or corrupting reports).
  2. Restore, rollback & migration: `holds` (existing O6 fixture reads verify cleanly and leave `docs/notes/sp5-fixtures` clean in git working tree).
  3. Old binaries / version fences: `not applicable` (transient directory lock file, not part of versioned O6 JSON schemas).
  4. Every path to the same invariant: `fixed here` (both writers `write_inventory_reports` and verified readers `load_verified_inventory_generation` enter `_inventory_publish_lock`; Win32 and POSIX branches both bind unlink/removal to lock ownership).
  5. Concurrency, shutdown & cutoffs: `fixed here` (eliminates NTFS `STATUS_DELETE_PENDING` `PermissionError` race under multi-subprocess writer + concurrent reader contention; bounded `access_denied < 200` retry prevents infinite spin on genuine ACL `EACCES`).
  6. Authority, identity & scope: `holds` (lock remains scoped per `.resolve()`d `output_dir`, independent of spoofable/split `TEMP`/`TMP` environment variables).
  7. Fail closed at limits & unknown: `fixed here` (`dwShareMode=0` blocks uncoordinated opens; non-transient Win32 errors and persistent `ERROR_ACCESS_DENIED` >= 200 retries raise `OSError` / `PermissionError` cleanly).
  8. What actually left & to whom: `holds` (only complete, digest-linked generations are ever observed by verified readers).
  9. The world outside the daemon: `fixed here` (Windows CPython `FILE_SHARE_DELETE` + NTFS `STATUS_DELETE_PENDING` behavior handled natively via Win32 exclusive `CreateFileW` + `FILE_FLAG_DELETE_ON_CLOSE`).
  10. Evidence & oracles: `fixed here` (10 consecutive stress runs of `test_r5_scanner_commonmark_legal_files_parity_tamper_and_cross_process_lock` with real OS subprocesses `p1`/`p2` + concurrent reader thread + different `TEMP`/`TMP` pass `10/10` with zero `PermissionError` and zero leftover `.inventory_sp5_catalog.lock`).
  11. The document agrees with itself: `holds` (`docs/design/sp5-b-license-import-inventory.md` §4 contract accurately matches `.inventory_sp5_catalog.lock` serialization and cleanup).
