# SP4 G1 — Independent review, Round 4

**Branch:** `sp4_review_promotion`
**HEAD:** `2e185a8f`
**Compared against:** `a8143af9` and `819ae93d`

The remediation closes the original calibration bypass for ordinary directory symlinks. Two P3 findings remain. No P1 or P2 findings were identified.

## 1. Findings

### P3-01 — Linked directories can be traversed before rejection

**Location:** `tests/architecture/test_gate_receipt.py:2537–2541`

**Invariant:** Discovery must reject prohibited directory links before descending into their targets.

**Lenses:** 4 — Every path to the same invariant, 9 — The world outside the daemon, 10 — Evidence and oracles.

The helper records linked directories and raises only after completing `os.walk()`.

Two cases remain problematic:

- A linked root is recorded but still passed to `os.walk()`.
- Windows junctions are recorded but remain in `dirnames`. CPython 3.14's `os.walk(followlinks=False)` checks `islink()` before descending, which does not exclude ordinary junctions.

I confirmed both traversal paths using in-memory instrumentation of the actual helper and the installed Windows Python runtime.

**Concrete failure scenario:** A junction beneath `tests/` points to a large directory outside the repository or back to an ancestor. Discovery can traverse the target before raising, potentially exhausting the test budget. The fix note's claim that rejection avoids cycles is therefore inaccurate.

The existing junction test verifies eventual rejection but cannot distinguish rejection before traversal from rejection afterward.

**Recommended correction:** Reject a linked root immediately. Inside the top-down walk, raise immediately upon detecting a linked child, before the generator resumes traversal.

**Adjacent variants to check next round:**

- Root symlinks and junctions.
- Nested junctions and ancestor cycles.
- Multiple junction aliases.
- Non-symlink directory reparse points.
- An assertion that prohibited targets are never scanned.

### P3-02 — Fix note retains the previous collection count

**Location:** `docs/reviews/2026-12-20-sp4-g1-shard-calibration-fix-note.md:84,139–140,220`

**Invariant:** Verification claims must correspond to the revision being reviewed and reconcile with the collected inventory.

**Lenses:** 10 — Evidence and oracles, 11 — The document agrees with itself.

I independently collected the HEAD inventory.

| Measurement | Result |
|---|---:|
| Baseline `819ae93d` | 5,381 |
| R3 `a8143af9` | 5,383 |
| R4 `2e185a8f` | **5,384** |
| Architecture cases at HEAD | 404 |
| Test modules | 263 |

The new linked-directory test accounts for the additional case.

**Concrete failure scenario:** A reviewer reproducing the documented verification at HEAD obtains 5,384 cases and cannot reconcile that result with the stated 5,383. The reported architecture result of 400 passed and four skipped is arithmetically consistent with the current collection.

**Recommended correction:** Preserve 5,383 where explicitly describing the historical R3 comparison. Update current verification to 5,384 and distinguish the three added oracle tests from the baseline.

**Adjacent variants to check next round:** Python 3.11 collection, historical versus current measurements, architecture totals and subsequent verification receipts.

## 2. R3 remediation assessment

| Area | Assessment |
|---|---|
| Ordinary directory symlinks | Closed |
| Nested directory symlinks | Closed by recursive inspection |
| Windows junction detection | Correct detection, premature traversal remains |
| Other directory reparse points | Attribute check is appropriate |
| Linked root | Detected, premature traversal remains |
| Additional `testpaths` roots | Correctly rejected |
| Multiple aliases | Detected subject to traversal finding |
| Ordinary `__pycache__` directories | No false positives observed |
| Broken directory symlinks | No demonstrated calibration bypass |
| Windows `_winapi.CreateJunction` | Runtime API and typeshed signature confirmed |
| POSIX `symlink_to` branch | Correct by inspection |
| Platform typing | No new typing defect identified |

## 3. Earlier regression checks

I reviewed the cumulative changes against `819ae93d` and independently exercised the relevant read-only assertions.

| Check | Result |
|---|---|
| Calibration reference coverage | PASS — 263/263 modules |
| Actual pytest modules versus reference | PASS — exact equality |
| Effective cost floor and embedded mutations | PASS |
| Wheel-fixture alignment | PASS |
| Synthetic scheduling inventory | PASS |
| Reference scheduling inventory | PASS |
| Exact allocation conservation | PASS |
| Additional test root rejection | PASS |
| CI workflow contract | PASS |
| Windows seven-partition configuration | Preserved |
| macOS two-partition configuration | Preserved |
| 300-second worker budget | Preserved |
| `git diff --check` | PASS |

Discovery took approximately **16–17 ms per invocation** on the current Windows tree, including 13 `__pycache__` directories. I found no material performance regression on the ordinary repository inventory.

The previously identified 295-second predicted Windows partition remains a timing risk requiring actual 3B/3C evidence.

## 4. Review boundaries

All 11 review lenses were considered. The outstanding findings concern traversal behavior and evidence accuracy. No new durable-state, migration, authority, disclosure or scheduling defect was identified.

Verification used Windows Python 3.14.7 and pytest 9.2.0. To maintain read-only operation, I disabled repository bytecode precompilation in memory during collection. The graphify launcher failed, so I relied on the requested diffs, installed runtime implementation and targeted probes.

I did not create physical junctions, execute the full architecture suite, rerun mypy, or execute Python 3.11, POSIX or hosted CI. Those results remain independently unverified.

No repository files were modified.

## Verdict: **Approve with findings**

The original R3 calibration omission is addressed. Both remaining P3 findings warrant correction, especially rejection before junction traversal. Neither demonstrates a regression in the current repository's calibrated schedule.