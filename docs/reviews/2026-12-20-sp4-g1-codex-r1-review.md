## Independent review — `fadafa49`

**Branch:** `sp4_review_promotion`
**Parent:** `819ae93d` — verified
**Findings:** 0 P1 · 2 P2 · 1 P3

The recalibration addresses the reported timeout, and the seven-partition Windows workflow is internally consistent. The main concern is that the regression protection remains narrower than the stated invariant.

### P2-01 — Calibration oracle protects only the original counterexamples

**Location:** `tests/architecture/test_sp4_remed_e_gate_f19.py:325–353`
**Lens:** 4 — Every path to the same invariant, 10 — Evidence and oracles.

**Invariant.** Every scheduling estimate covered by the calibration policy must remain consistent with its trusted reference measurement.

The oracle checks only the 16 raised entries. It does not cover the remaining measured files, serial estimates, default-cost estimates or effective scheduling behavior.

I independently exercised the oracle in memory.

| Probe | Result |
|---|---|
| Parent weights | Correctly rejected 16 entries |
| Current weights | Passed |
| Reduce `test_sp4_remed_d_m2.py` from 236,600 to 43,000 ms | **Passed incorrectly** |

**Failure scenario.** The last mutation reproduces the original failure class on another expensive file. In my reconstructed seven-partition schedule, M2 moves from an isolated shard to a shard containing 13 files, with approximately 154 seconds of additional estimated work. The new oracle remains green.

**Recommended correction.** Retain a complete reference calibration dataset, identify its measurement provenance, and check effective estimates through `_estimated_file_cost_ms` and `_estimated_serial_cost_ms`. Define the permitted measurement tolerance explicitly.

**Adjacent variants:** deleted weight entries, renamed files, default-cost fallback, mixed serial/parallel files, future failed-fast measurements and newly introduced expensive suites.

### P2-02 — Wheel multiplier satisfies a synthetic inventory contract that can diverge from execution

**Location:** `scripts/gate.py:352–353,653–661`, `tests/architecture/test_gate_receipt.py:2583–2609`
**Lens:** 4 — Every path to the same invariant, 10 — Evidence and oracles.

**Invariant.** A scheduling contract intended to protect the actual gate must evaluate a representative execution inventory.

The wheel test constructs exactly one synthetic test case per file. Production scheduling uses collected node counts and removes serial cases before sharding.

This matters because the 1.071 multiplier places the wheel group extremely close to the one-shard threshold.

| Inventory | Wheel shards | Margin above one-shard threshold |
|---|---|---:|
| Architecture test inventory | `[0, 1]` | 577 ms |
| Reconstructed parallel inventory | `[0, 1]` | 462 ms |
| Reconstructed inventory with 93 additional default-cost cases | `[0]` | −3 ms |

The last mutation adds cases to an existing unweighted file. The architecture test's synthetic inventory remains unchanged.

**Failure scenario.** A parameterization expansion changes the production wheel prefix while the contract test continues passing. The current multiplier also influences Windows and macOS partition placement, despite being selected against an unpartitioned fixture.

The minimal-prefix algorithm itself appears consistent with its documented behavior. The underlying weakness is the unconditional `[0, 1]` assertion and its synthetic input.

**Recommended correction.** Decide whether two wheel shards are an explicit operational requirement or an expected consequence of measured costs. If mandatory, encode that scheduling policy directly and test it using representative inventories. Otherwise, assert the minimum-prefix calculation and load properties without continually inflating measurements.

**Adjacent variants:** serial exclusion, parameterized suites, additional unweighted files, wheel setup overhead, two-partition macOS, seven-partition Windows and explicit shard counts.

### P3-01 — Fix note overstates calibration guarantees

**Location:** `docs/reviews/2026-12-20-sp4-g1-shard-calibration-fix-note.md:74,98–110,148–151`
**Lens:** 11 — The document agrees with itself, 10 — Evidence and oracles.

**Invariant.** The documented guarantee must match the measurement policy and the evidence actually obtained.

Three statements need qualification.

- The absolute prohibition on underestimation conflicts with the accepted two-second tolerance.
- The assertion that overestimation only loosens packing contradicts the note's own explanation of how increased fair-share targets cause additional files to be stacked onto expensive shards.
- The approximately ten-second prediction bias is derived from a small set of completed observations. It should not be treated as guaranteed safety margin.

**Failure scenario.** A future maintainer raises a set of already conservative weights, assumes that this cannot make scheduling worse, and inadvertently changes the allocation of another expensive suite.

**Recommended correction.** Document the tolerance, distinguish scheduling weights from observed durations, and describe the estimated bias as an observation with uncertainty.

**Adjacent variants:** serial phase estimates versus individual serial-file measurements, hosted versus local timings, failed-fast samples and future recalibrations.

---

## Scheduling and budget assessment

I reconstructed the scheduler using the committed scheduling functions, all 263 test files, source-derived test definitions and serial prefixes.

These are scheduling estimates. The reconstruction does not reproduce the complete parameterized pytest collection or actual wall-clock execution.

| Windows partition | Largest estimated parallel shard | Estimated serial tail | Key observation |
|---|---:|---:|---|
| 0/7 | 221.6 s | 7.3 s | |
| 1/7 | 224.6 s | 6.3 s | |
| 2/7 | 215.4 s | 0 s | `host_profile` isolated |
| 3/7 | 236.6 s | 1.8 s | `remed_d_m2` isolated |
| 4/7 | 240.0 s | 0 s | `apply_backup_mode` |
| 5/7 | 94.4 s | 118.3 s | Serial-heavy |
| 6/7 | 146.8 s | 65.2 s | Serial-heavy |

**Seven partitions are a plausible improvement.** The reconstruction confirms that the two critical expensive files occupy separate, isolated parallel shards.

The M2 risk is honestly disclosed. Using the reported observed duration gives approximately:

`61 + 227 + 8 + 1.8 = 297.8 seconds`

That leaves roughly **2.2 seconds of nominal headroom** before accounting for prediction bias. Ordinary timing variation could consume it.

Raising-only is a defensible calibration decision when hosted measurements are slower than local observations. It does not guarantee monotonically improving partition balance.

The macOS two-partition layout remains structurally valid, although its changed allocation requires hosted measurement. The unpartitioned wheel contract establishes scheduling properties only. It does not establish completion within 300 seconds.

## CI workflow review

| Check | Result |
|---|---|
| Windows Python 3.11 and 3.14 matrix | Pass |
| Windows partition indices `0..6` | Pass |
| Worker command `/7` | Pass |
| Artifact upload naming | Pass |
| Seven corresponding downloads | Pass |
| Aggregate directory structure | Pass |
| `--partition-count 7` | Pass |
| Missing, duplicate and mismatched partition rejection | Pass |
| macOS `/2` preserved | Pass |
| Active six-partition assumptions | None found in reviewed executable paths |
| Main-checkout closure plan | Seven-partition commands verified |
| 300-second budget | Unchanged |
| Per-test deadlines | Unchanged |

Aggregate validation at `scripts/gate.py:2738–2760` correctly rejects mismatched counts and missing partitions. The additional download's `continue-on-error` does not create an aggregate acceptance bypass.

I found no CI workflow defect introduced by this commit.

## Verification boundaries

I reviewed the commit and parent diff, fix note, all 11 review lenses, scheduling code, workflow and relevant architecture contracts. I also performed the in-memory mutation and scheduling probes described above.

Graphify and the project virtual-environment launcher were blocked by Windows permissions. I used read-only source inspection and the available system Python for scheduler reconstruction. I did not independently rerun pytest, inspect the complete original JUnit dataset, or execute 3B/3C. No files were modified.

The resealed 3B and hosted 3C runs remain necessary acceptance evidence. Neither finding justifies relaxing the existing budget or deadlines.

## Verdict: **Request changes**

The operational fix is credible. Close P2-01 and P2-02 before treating the calibration regression protection as complete, and correct the fix note alongside them. Preserve the seven Windows partitions and the existing 300-second budget.