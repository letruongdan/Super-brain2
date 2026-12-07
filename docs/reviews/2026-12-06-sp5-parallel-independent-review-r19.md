# SP5 Parallel Work — Round 19 Dual Independent Review Record

- **Branch:** `sp5_parallel_work`
- **Baseline SHA:** `bd4ef4bab7e0066589565de88935e0f97e6d683b`
- **Reviewed Target Commit (`R19_SHA`):** `e8fdf75c71de09126640523d1fa634a42fec940e`
- **Reviewed Tree Hash (`HEAD^{tree}`):** `ee568509a688e12349ab0203bc41a24216610a84`
- **Prior Remediation Notes:** [r17-fix-note.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp5_parallel_work/docs/reviews/2026-12-06-sp5-parallel-r17-fix-note.md), [r18-fix-note.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp5_parallel_work/docs/reviews/2026-12-06-sp5-parallel-r18-fix-note.md)
- **Overall Dual Verdict:** **`Verdict: APPROVE`** (both independent reviewers returned `Verdict: APPROVE` with **0 P0/P1/P2 blocking findings**)

---

## 1. Independent Reviewer Verdicts (on `e8fdf75c71de09126640523d1fa634a42fec940e`)

1. **Codex CLI (`codex exec --sandbox read-only`, external out-of-repo output `codex-sp5-review-r19.md`):**
   - **Verdict:** **`Verdict: APPROVE`** (0 P0/P1/P2 findings; 4 non-blocking P3 observations).
   - **Verified Closed:** `R18-1` (P2), `R18-2` (P3, modulo adjacent P3-1/P3-2), `R18-3` (P3, modulo doc phrasing P3-4), `R18-4` (P3), `Subagent Finding 1` (P2), and `Subagent Finding 2` newline observation (modulo `R19-3` span erratum).
   - **Non-blocking P3s Recorded:**
     - `R19-1` (`Lens #8`): `load_verified_inventory_generation` (`scripts/inventory_sp5_catalog.py:1552-1554`) interpolates `output_dir` when the top-level directory itself is missing, and unconditional `os.close(fd)` in `finally` (`:1532-1535`) could mask or raise raw `OSError` if closing fails.
     - `R19-2` (`Lens #10`): Entry tests exercise `_require_enum` via `_parse_inventory_entry_from_dict` rather than isolating direct `LicenseInfo.from_dict`, UTF-8 decode traceback suppression, and directory-path traceback checks independently.
     - `R19-3` (`Lens #11`): `docs/reviews/2026-12-06-sp5-parallel-r18-fix-note.md:119` misattributed `:1581-1587` (`scan_meta`) to R18 `e874b068`; in R18 it sat at `:1574-1581`, and in R19 `e8fdf75c` at `:1580-1587` (`try: validate_json(scan_meta)` at `:1581-1587`).
     - `R19-4` (`Lens #10`): Clarify that in the unbuffered test only local was padded > 16 KiB (`cap=100` hit agency at `101` bytes; `cap=8191` hit local at `8,192` bytes) and that each `os.read` call requests `cap_plus_one - total`.
2. **Fresh Read-Only `research` Subagent (`cf748ed3`, `Independent SP5 R19 Reviewer`):**
   - **Verdict:** **`Verdict: APPROVE`** (0 P0/P1/P2 findings; 1 non-blocking P3 observation `R19-P3-1` matching `Codex R19-3`).
   - Independently verified all 294 `src/**/*.py` files (`OVER_600: []`, max `600` at `src/superbrain/storage/store.py`), verified all three committed O6 JSON SHA-256 digests, verified all 11 lenses hold on code/tests, and ran independent in-memory checks on `LicenseInfo.from_dict` / `ImportTargetScope.from_dict` (`from None`) and `Path.is_file`/`Path.open` inheritance in Python 3.14.

---

## 2. Clean-Tree Verification Gates (Executed Directly on `e8fdf75c71de09126640523d1fa634a42fec940e`)

Recorded verbatim in out-of-repo review artifact `r19-gate-receipt.txt` (not a committed repo path), with `GIT_HEAD_AT_GATE_START == GIT_HEAD_AT_GATE_END == e8fdf75c71de09126640523d1fa634a42fec940e`, `GIT_TREE_AT_GATE_START == GIT_TREE_AT_GATE_END == ee568509a688e12349ab0203bc41a24216610a84`, and `GIT_STATUS_AT_GATE_START == GIT_STATUS_AT_GATE_END == CLEAN` on `Windows-11-10.0.26300-SP0` / Python `3.14.3`:

| Gate | Result | Details |
|---|---|---|
| `uv run --locked ruff check src tests scripts` | **EXIT 0** | `All checks passed!` |
| `uv run --locked mypy --no-incremental` | **EXIT 0** | `Success: no issues found in 589 source files` |
| `uv run --locked lint-imports` | **EXIT 0** | `Analyzed 294 files, 1943 dependencies`, `Contracts: 2 kept, 0 broken.` |
| `uv run --locked pytest -q` (5 SP5 test suites) | **EXIT 0** | `100 passed in 18.23s` |
| `uv run --locked pytest -q tests/architecture tests/core tests/contract tests/adapters tests/domain` | **EXIT 0** | `741 passed, 12 skipped in 140.19s` |
| `uv run --locked python scripts/inventory_sp5_catalog.py --generated-at "2026-12-06T07:42:00Z"` | **EXIT 0** | `O6_COUNTS=(448, 190, 20)`, `O6_DIFF_BYTES=0`, `LOCK_EXISTS=False` |
| `src/**/*.py <= 600` line budget | **PASS** | `OVER_600=[]` (`store.py=600`, `_license_evidence.py=599`, `catalog_import.py=580`, `domain/catalog/__init__.py=388`, `_host_path.py=174`) |

> [!NOTE]
> Scope note: Clean-tree execution was performed on `Windows-11-10.0.26300-SP0` / Python `3.14.3`; POSIX `O_NONBLOCK`/`O_NOFOLLOW`, lock-file `.open("a+b")`, and `S_IFIFO` behavior were verified structurally and via spy/fstat simulation under Windows test execution, not natively on a POSIX kernel.

---

## 3. Erratum Closing `R19-3` / `R19-P3-1` & `R19-4` Clarifications

- **`r18-fix-note.md:119` erratum:** For `r17-fix-note.md:39`, `scan_metadata` validation sat at `scripts/inventory_sp5_catalog.py:1542-1549` in R17 (`031de2fa`), `:1574-1581` in R18 (`e874b068`, making `r17-fix-note.md:39` exact for R18), and `:1580-1587` in R19 (`e8fdf75c`).
- **`r18-fix-note.md` measurement clarification (`R19-4`):** In `tests/domain/test_sp5_catalog_import.py:3489-3557`, `padded_loc` is padded > 16 KiB (`"pad": "l" * 20000`) while `padded_ag` is `< 8191` bytes; at `raw_cap=100` `load_verified_inventory_generation` stops after reading `101` bytes from `inventory_agency_agents_v1.json`, and at `raw_cap=8191` it stops after reading `8,192` bytes from `inventory_local_skills_v1.json`, with each `os.read(fd, ...)` call capped to remaining budget `<= raw_cap + 1`.
