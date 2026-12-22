# Re-review verdict — Changes requested

**0 P1 · 0 P2 · 2 P3**

Reviewed `36ea155c` and `010a1c38` on `sp4_review_promotion`. The calibration and reseal are technically sound. Two documentation issues remain.

## R1 closure assessment

| R1 finding | Verdict |
|---|---|
| P2 — Frozen manifest stale | Repository fix verified. CI synchronization intentionally pending. |
| P3a — Calibration rounding | Closed |
| P3b — Unverified timing claim | Closed. Structural completion and measured margin are now distinguished. |

## Remaining findings

### P3 — Verification section still lists the completed reseal as pending

**Location:** [Fix note:92](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L92)
**Lens:** 10 — Evidence and oracles, 11 — Document consistency.

**Invariant:** Every verification status must accurately reflect the reviewed candidate and distinguish completed operations from outstanding acceptance gates.

Commit `010a1c38` completed the reseal. I independently verified the expected digest against all 339 files. Line 92 still lists resealing as pending, contradicting lines 100–109.

**Failure scenario:** A subsequent operator follows the verification checklist and unnecessarily reseals the already verified candidate.

**Required correction:** Record the completed reseal and digest. Retain the dual-interpreter 3B run and subsequent CI variable synchronization as pending.

**Adjacent variants:** Verification checklist, R1 response, retained digest, candidate-bound receipts and final acceptance report.

### P3 — Per-finding lens tables are incomplete

**Location:** [Fix note:106–110, 121–123, 135–137](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L106)
**Lens:** 4 — Every path, 6 — Authority, 11 — Document consistency.

**Invariant:** Each finding must independently account for all eleven review lenses, with an explicit disposition and reason for each.

All three responses collapse the remaining lenses into a blanket “Every other lens: not applicable.” This conflicts with the repository’s explicit per-lens requirement.

The manifest response is particularly problematic because authority and identity directly apply to the independently retained CI digest.

**Failure scenario:** A locally valid manifest is considered fully approved while its external authority record remains unsynchronized, with the applicable authority lens classified as irrelevant.

**Required correction:** Expand each response into eleven individual lens dispositions. Explicitly address manifest authority, selector completeness and pending CI synchronization.

**Adjacent variants:** Removed or renamed selectors, stale external digests, before/after CI checks, calibration discovery and scheduling changes.

## Independently verified

| Check | Result |
|---|---|
| Branch and commit ancestry | Pass |
| Manifest verification using supplied digest | **Pass — 339 files** |
| New native-probe selector and file digest | Pass |
| Three existing file hashes refreshed | Pass |
| Removed or renamed selectors | None |
| Profile calibration | 106,905 → 107,000 → 149,800 ms |
| Native-probe calibration | 62,098 → 62,100 → 86,940 ms |
| G2 calibration | 24,800 → 34,720 ms |
| G1 calibration oracle, direct invocation on CPython 3.14.7 | Pass |
| Structural split versus measured timing distinction | Pass |
| Fresh dual-interpreter 3B | Intentionally pending |
| CI variable synchronization | Intentionally pending |

The ordinary `git diff --check` also reports CRLF-related whitespace warnings across the fix note. It passes with `cr-at-eol` enabled.

**Recommendation:** Correct the two documentation findings. No further scheduling-code or manifest changes are indicated by this review. The fresh 3B run remains necessary to establish the 10% timing margin.

Read-only review completed. No files changed or CI variables updated.