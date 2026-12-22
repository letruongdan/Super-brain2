# SP4 G1 — Independent review, Round 2

**Commit:** `28cca137`
**Branch:** `sp4_review_promotion`
**Compared against:** `fadafa49` and `819ae93d`

The remediation substantially improves calibration coverage and removes the artificial wheel multiplier. I found one remaining P2 gap and two P3 findings. The seven-partition configuration and existing deadlines should remain unchanged.

## 1. Round-1 findings

| Finding | Round-2 assessment |
|---|---|
| P2-01 — Narrow calibration oracle | **Partially closed** |
| P2-02 — Synthetic wheel multiplier | **Closed** |
| P3-01 — Overstated guarantees | **Substantially closed**, with documentation discrepancies below |

## 2. Findings

### P2-01 — New pytest-compatible files can bypass calibration

**Location:** `tests/architecture/test_sp4_remed_e_gate_f19.py:621–625`, `tests/architecture/test_gate_receipt.py:2511,2588`

**Lens:** 4 — Every path to the same invariant, 7 — Fail closed on the unknown, 10 — Evidence and oracles.

**Invariant:** Every test file eligible for gate scheduling must have a reference calibration entry.

The oracle discovers files using `rglob("test_*.py")`. Pytest's installed default configuration accepts both `test_*.py` and `*_test.py`. The repository does not override that configuration.

I independently simulated both additions in memory.

| New file | Gate accepts node | Calibration oracle |
|---|---|---|
| `tests/integration/test_slow.py` | Yes | Correctly rejected |
| `tests/integration/slow_test.py` | Yes | **Passed incorrectly** |

The wheel fixture discovery and synthetic inventory have the same exclusion.

**Failure scenario:** A developer adds `slow_test.py` containing one integration test that takes 180 seconds. The gate schedules it using the default 20 ms estimate. The calibration oracle remains green, allowing the original underestimation failure class to recur.

**Recommended correction:** Align discovery with pytest's accepted filename patterns across the calibration oracle, wheel fixture discovery and synthetic inventory. Add an independent mutation covering the suffix form.

**Adjacent variants:** Renaming an existing file to the suffix form alongside removal of its old reference, suffix-named wheel suites, nested test directories and future changes to pytest discovery configuration.

### P3-01 — Wheel contract can accept an incomplete allocation

**Location:** `tests/architecture/test_gate_receipt.py:2599–2625`

**Lens:** 10 — Evidence and oracles.

**Invariant:** The shard plan must assign every scheduled file exactly once while satisfying the prefix, balance and ordering requirements.

The revised contract checks the wheel-bearing shard indices, overflow, spread, estimated balance and I/O order. It does not independently assert exact inventory conservation.

I mutated `shard_files` in memory to omit `tests/integration/test_t9_benchmark_scratch.py` from its returned groups. The complete revised scheduling assertion block passed on both inventories.

The omitted wheel suite weighs 4,800 ms, below the permitted 5,000 ms load imbalance.

**Failure scenario:** A scheduling regression silently drops a small wheel suite. The architecture contract passes. The gate's downstream outcome reconciliation should subsequently reject the incomplete execution, limiting the severity.

**Recommended correction:** Compare the flattened allocation against the expected file inventory using multiplicities before evaluating scheduling properties.

**Adjacent variants:** Duplicate assignments, omitted non-wheel files, dropping a file while duplicating another of comparable cost, and missing files under a multi-shard wheel prefix.

### P3-02 — Fix note contains unreconciled measurement counts

**Location:** `docs/reviews/2026-12-20-sp4-g1-shard-calibration-fix-note.md:27–30,53–56,121,167`

**Lens:** 11 — The document agrees with itself, 10 — Evidence and oracles.

**Invariant:** Reported measurement counts and calibration changes must be reproducible from the identified baseline and reference dataset.

I found three discrepancies.

- The note reports **17 parallel weights changed**. Relative to `819ae93d`, 31 parallel weights changed, including 18 increases and 13 decreases. Seventeen estimates were originally below the permitted calibration floor.
- Reconstructing the original partition 2/6 using the committed reference counts produces **930 parallel cases and one serial case**. The note reports 926 parallel tests passed without accounting for the remaining four cases. Skips could explain this, but I could not verify that from the original JUnit evidence.
- The unconditional guarantee covering new test files exceeds the filename discovery coverage demonstrated in P2-01.

**Failure scenario:** A future reviewer attempts to reproduce calibration from the documented counts and cannot distinguish excluded cases, skipped cases and missing measurements.

**Recommended correction:** Separate the number of under-calibrated entries from total weight changes, reconcile collected versus passed/skipped outcomes, and align the discovery guarantee with the implemented oracle.

**Adjacent variants:** Per-Python case counts, serial-only files, failed-fast measurements and rounding of zero-duration entries.

## 3. Independent mutation results

I executed the committed calibration oracle directly in memory.

| Mutation | Result |
|---|---|
| Current calibration | Pass |
| M2 reduced to 43,000 ms | Rejected |
| `apply_backup_mode` reduced to 1 ms | Rejected |
| Delete `test_runtime.py` weight | Rejected through default fallback |
| Delete serial crash-recovery weight | Rejected through 3,000 ms fallback |
| Add `test_slow.py` | Rejected |
| Add `slow_test.py` | **Survived** |
| Set default parallel cost to zero | Survived within stated tolerance |
| Force wheel prefix to one | Rejected by existing high-wheel-share test |
| Omit 4,800 ms wheel suite | **Survived revised scheduling contract** |

The zero-default mutation deserves qualification. The largest current parallel measurement relying on the default is 1,300 ms. Consequently, zero remains within the explicit 2,000 ms tolerance for every such file. This is consistent with the stated numerical invariant, although it leaves the default-cost policy weakly protected.

## 4. Wheel multiplier and prefix assessment

**P2-02 is closed.** I found no operational requirement mandating exactly two wheel shards.

All 15 wheel weights match the independent calculation of `max(round(old_weight / 1.62), reference_measurement)` using `819ae93d` as the baseline.

| Inventory | Wheel shards | Maximum load difference |
|---|---|---:|
| One case per file | `[0]` | 1 ms |
| Reference parallel counts | `[0]` | 1 ms |

For a prefix of one:

- Shard-zero overflow is meaningful and passes.
- The top-two non-wheel spread is meaningful and passes.
- The conditional top-two wheel spread is correctly disabled.
- The conditional shard-one wheel-tail assertion is correctly disabled.
- Storage staggering and wheel-first ordering remain meaningful.

The separate high-wheel-share test at `test_gate_receipt.py:2377–2398` exercises a two-shard prefix and rejected my constant-one mutation.

The remaining weakness concerns inventory conservation, as described in P3-01.

## 5. Seven-partition schedule

I reconstructed the schedule using the production partitioning and sharding functions, 263 reference files, 5,349 parallel cases and 32 serial cases.

| Windows partition | Largest summed reference shard | Estimated serial tail |
|---|---:|---:|
| 0/7 | 153.4 s | 18.0 s |
| 1/7 | **227.2 s — M2 alone** | **0 s** |
| 2/7 | 199.6 s | 0 s |
| 3/7 | 93.5 s | 68.5 s |
| 4/7 | 74.5 s | 108.5 s |
| 5/7 | 165.6 s | 9.1 s |
| 6/7 | **215.4 s — host_profile alone** | **0 s** |

Both critical files remain isolated in the predicted partitions.

The serial crash-recovery estimate of **10,300 ms** matches the reference. I found no incorrect wheel estimate or remaining effective estimate below the committed reference beyond the stated tolerance.

The M2 partition remains the principal timing risk. Applying the note's approximate overheads gives `61 + 227.2 + 8 = 296.2 seconds`, leaving approximately **3.8 seconds of nominal headroom**. The observed prediction bias cannot be relied upon as guaranteed capacity.

The residual risks concerning hosted Windows timing, macOS allocation and overestimation are appropriately disclosed.

## 6. Additional verification

| Check | Result |
|---|---|
| Windows worker and aggregate count | Seven, consistent |
| macOS partition count | Two, unchanged |
| 300-second worker budget | Unchanged |
| Per-test deadlines | Unchanged |
| Reference dataset structural checks | Pass |
| Lazy import and module initialization | Pass |
| Calibration oracle execution | Approximately 11 ms |
| Revised wheel scheduling assertion block | Approximately 15 ms |
| `git diff --check` | Pass |

I found no circular-import failure or material runtime regression in the exercised paths.

**Verification boundaries:** Graphify's launcher failed, so I used read-only source inspection and system Python with the repository dependencies. I executed the oracle, scheduling assertions and mutations in memory. I did not independently rerun the full pytest suite, inspect the original JUnit files, reproduce per-interpreter timings, or execute 3B/3C. No files were modified.

The resealed 3B and hosted 3C runs remain necessary acceptance evidence.

## Verdict: Request changes

Close the remaining P2 filename-discovery gap before accepting G1. Address the two P3 findings alongside it. Preserve seven Windows partitions, two macOS partitions, the 300-second budget and all existing per-test deadlines.