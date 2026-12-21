## Review verdict — Changes requested

**0 P1 · 1 P2 · 2 P3**

The test split itself is sound. I found no behavioral regression, lost coverage, or duplicate collection. The outstanding issues concern the seal and accuracy of the fix note.

### P2 — Frozen test manifest is stale

**Location:** `.verification/task9-seal.json:17,94,195,536`
**Lens:** Authority, fail-closed

**Invariant:** Every acceptance input must belong to the independently approved manifest and match its frozen digest.

I compared the manifest against the checkout and confirmed three mismatches:

- `scripts/gate.py`
- `tests/architecture/test_sp4_remed_e_gate_f19.py`
- `tests/integration/test_sp4_review_host_profile.py`

The new `test_sp4_review_host_native_probe.py` is also absent from the selectors.

**Failure scenario:** CI executes `.github/workflows/ci.yml:62–70` and rejects the candidate before acceptance testing.

**Required action:** Complete the independent reseal, include the new selector, and synchronize the retained `T9_TEST_SEAL_R19_SHA256` digest. The fix note already acknowledges this pending step at line 89.

**Adjacent variants:** Removed selectors, renamed files, before/after CI verification, repository variable synchronization, and candidate-bound gate receipts.

### P3 — Calibration rounding contradicts the documented convention

**Location:** `tests/architecture/test_sp4_remed_e_gate_f19.py:335,506`, `scripts/gate.py:356,388`, fix note lines 25–32
**Lens:** Evidence, document

**Invariant:** Published calibration values must follow the documented rounding rule, and derived weights must be reproducible from the measurements.

| Measurement | Profile | Native probe |
|---|---:|---:|
| Reported maximum JUnit time | 106,905 ms | 62,098 ms |
| Rounded **up** to 100 ms | 107,000 ms | 62,100 ms |
| Committed reference | 106,900 ms | 62,100 ms |
| Committed weight | 149,660 ms | 86,940 ms |
| Weight under documented rounding | 149,800 ms | 86,940 ms |

**Failure scenario:** An independent recalibration following the documented ceiling rule produces a different reference and weight for `host_profile`.

The discrepancy is operationally negligible. The G1 oracle passes because its tolerance is 2,000 ms. The claim of exactly following the documented convention remains inaccurate.

**Required action:** Either use the ceiling-derived values or explicitly document the standalone rounding exception and apply it consistently.

**Adjacent variants:** G2 standalone calibration, other rounded references, JUnit versus call-time measurements, and the calibration provenance comment at lines 332–337.

### P3 — The fix note marks an unverified timing invariant as fixed

**Location:** `docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md:49,74–75,80,89`
**Lens:** Evidence, concurrency, document

**Invariant:** A measured runtime guarantee requires measurements from the candidate under the scheduling conditions covered by that guarantee.

The note correctly identifies the post-reseal 3B run as pending, but simultaneously marks partition 6 **fixed here** and states that the split only shortens the longest shard.

**Failure scenario:** Rebalancing moves other files between shards, concurrent resource contention changes their durations, and a candidate shard fails the 10% margin despite both standalone modules passing.

**Required action:** Mark the timing result as predicted or pending until the fresh dual-interpreter gate receipts establish it. Distinguish the completed structural split from the measured budget outcome.

**Adjacent variants:** All seven partitions, both interpreters, serial tails, wheel-shard placement, and actual shard timeouts after setup.

## Verified without findings

| Check | Result |
|---|---|
| Commit and parent identity | Confirmed |
| All function definitions, including decorators and bodies | Exact multiset equality, 164 → 161 + 3 |
| Test definitions | 148 → 145 + 3 |
| Parameterized case count | 150 → 147 + 3 by static inspection |
| Imported `test_*` symbols | None |
| `pyc_ready` before probe snapshot | Preserved |
| `review_profile` before `probe_o9_hosts` | Preserved |
| Module-level fixtures and inherited marks | No dependency lost |
| Monkeypatch targets | Preserved |
| Four imported helpers | Compatible |
| G1 calibration oracle | **Passed** through direct invocation on CPython 3.14 |
| Existing tracked mutation scripts and workflow node selectors | No additional required changes identified |
| `git diff --check` | Clean |

**Verification boundary:** This was a read-only review. I did not execute the full native-probe integration tests or dual-Python gate, and I could not independently reproduce the reported standalone timings from local receipts. The collection counts above are derived from exact source comparison and parameterization.

**Recommendation:** Accept the test relocation technically. Resolve the documentation inconsistencies and complete the independent reseal and fresh 3B verification before closing the timing finding.