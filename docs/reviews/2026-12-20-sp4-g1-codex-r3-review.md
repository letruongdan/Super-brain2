# SP4 G1 — Independent review, Round 3

**Commit:** `a8143af9`
**Branch:** `sp4_review_promotion`
**Compared against:** `28cca137` and `819ae93d`

All three R2 findings are resolved for the current repository inventory. I found one additional P3 discovery edge case. No P1 or P2 findings remain.

## 1. R2 findings

| Finding | R3 assessment |
|---|---|
| P2-01 — `*_test.py` discovery bypass | **Closed** |
| P3-01 — Incomplete shard allocation | **Closed** |
| P3-02 — Unreconciled measurement counts | **Closed**, subject to the historical receipt limitation below |

## 2. New finding

### P3-01 — Directory symlinks can bypass calibration discovery

**Location:** `tests/architecture/test_gate_receipt.py:2520–2523`, `tests/architecture/test_sp4_remed_e_gate_f19.py:627`

**Invariant:** Every test module collected for scheduling must be represented in the calibration inventory.

**Lenses:** 4 — Every path to the same invariant, 9 — The world outside the daemon, 10 — Evidence and oracles.

The shared discovery helper uses `Path.rglob()`, which does not recursively traverse directory symlinks by default. I inspected the installed pytest 9.2.0 implementation. Both its directory and package collectors use `DirEntry.is_dir()`, which follows directory symlinks.

**Concrete failure scenario:** A future macOS checkout contains a tracked directory symlink under `tests/` pointing to a suite elsewhere in the repository. That suite contains `test_expensive.py`. Pytest can collect the module through the symlink, while calibration discovery, wheel-fixture discovery and the synthetic inventory all omit it.

There are currently no tracked symlinks under `tests/`. This is a latent discrepancy with no demonstrated impact on the current schedule.

**Recommended correction:** Either explicitly reject directory symlinks beneath the scheduled test tree or validate calibration coverage against pytest's actual collected module paths. Avoid unrestricted recursive symlink traversal because of cycles.

**Adjacent variants to check next round:**

- Nested directory symlinks and Windows junctions.
- Multiple aliases to the same physical suite.
- Additional `testpaths` roots.
- Collection plugins that introduce modules outside ordinary filename discovery.

## 3. Discovery verification

I independently ran pytest collection twice on Windows using Python 3.14 and the repository dependencies.

| Configuration | Cases | Modules |
|---|---:|---:|
| Previous default patterns, restored through `-o` | 5,383 | 263 |
| New pinned `test_*.py` pattern | 5,383 | 263 |

Both produced the **same ordered node-ID SHA-256 digest**.

```text
d9c2aebd24dcbe2ae1c2e22d6a5536431e8cc9d0a4b4b6327f61d92dca5f0bbd
```

The pin does not change the current collected inventory.

| Discovery path | Assessment |
|---|---|
| `scripts/gate.py:1711` | Uses pytest collection directly and inherits the pin. |
| Calibration oracle | Uses the shared helper. All 263 reference entries match. |
| Wheel-fixture discovery | Uses the shared helper. Alignment assertion passed. |
| Synthetic inventory | Uses the shared helper. |
| `tests/conftest.py` | No competing collection hook found. |
| `tests.support.inc2_fixture` | No competing collection hook found. |
| Installed pytest entry-point plugins | None detected in the inspected environment. |
| `testpaths` | Currently restricted to `tests`, matching the helper's root. |
| `.github/workflows/windows-m1.yml:143` | Separate changed-suite selection already uses the prefix convention. |

A future expansion of `testpaths` or addition of a custom collector would require revisiting this contract. The current helper reads only `python_files`.

## 4. Allocation conservation

The new assertion at `tests/architecture/test_gate_receipt.py:2619–2621` correctly compares file multiplicities against exactly one occurrence of every expected file.

I executed the scheduling assertion block and six independent in-memory mutations.

| Mutation | Synthetic inventory | Reference inventory |
|---|---|---|
| Original allocation | PASS | PASS |
| Omit 4,800 ms wheel suite | Rejected | Rejected |
| Duplicate an assigned file | Rejected | Rejected |
| Drop one file and duplicate another | Rejected | Rejected |

A genuine exchange of two files between shards preserves inventory conservation and is appropriately evaluated by the separate scheduling assertions.

**R2 P3-01 is closed.**

## 5. Measurement reconciliation

I reconstructed the baseline estimates and partition allocation using `819ae93d` and the committed reference dataset.

| Measurement | Independently verified |
|---|---:|
| Parallel entries raised | 18 |
| Parallel entries lowered | 13 |
| Parallel entries added or removed | 0 |
| Serial entries raised | 1 |
| Original parallel floor violations | 17 |
| Original serial floor violations | 1 |
| Remaining floor violations | 0 |
| Baseline reference cases | 5,381 |

The original partition 2/6 reconstructs as follows.

| Shard | Parallel cases | Serial cases | Windows skips |
|---|---:|---:|---:|
| 0 | 238 | 1 | 4 |
| 1 | 17 | 0 | 0 |
| 2 | 219 | 0 | 0 |
| 3 | 456 | 0 | 0 |
| **Total** | **930** | **1** | **4** |

I independently evaluated the Windows skip markers. Three belong to `test_remediation_c08_r6_root_itself.py` and one to `test_t9_linux_scan_budget.py`, all assigned to shard 0.

The arithmetic **930 = 926 passed + 4 skipped** is consistent with the reconstructed inventory. The original JUnit receipts were unavailable, so the historical 926 successful outcomes remain author-reported.

## 6. Compatibility and budget

- `tomllib` is compatible with the project's Python `>=3.11` requirement.
- The lazy reverse import avoids a module-initialization cycle. Both import directions worked during verification.
- The helper introduces no production dependency or gate runtime change.
- Windows retains seven partitions, including seven aggregate downloads.
- macOS retains two partitions.
- The 300-second worker budget and per-test deadlines remain unchanged.
- The CI workflow contract assertion and `git diff --check` passed.

The predicted 295-second Windows partition remains a meaningful timing risk requiring 3B/3C evidence.

## 7. Verification boundaries

Graphify's launcher failed. I used read-only source inspection, actual pytest collection, scheduler reconstruction and in-memory mutations. For read-only collection, I disabled the repository's bytecode-precompilation action in memory. I did not execute the full test suite, Python 3.11 collection, macOS workers or hosted CI.

No repository files were modified.

## Verdict: **Approve with findings**

The R2 remediation resolves the reported defects. The remaining P3 directory-symlink discrepancy warrants follow-up without blocking the current seven-partition calibration candidate from proceeding to 3B verification.