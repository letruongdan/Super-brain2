# Round 3 verdict — Changes requested

**0 P1 · 0 P2 · 2 P3**

Reviewed `2f8bbd4b` on `sp4_review_promotion`, including the complete fix note and all four specified commits.

## R2 closure assessment

| Finding | Verdict |
|---|---|
| R2-P3a — Stale verification status | **Closed** |
| R2-P3b — Incomplete per-finding lens tables | **Partially closed** — all three R1 tables are expanded, but the R2 responses repeat the omission. |

## Findings

### P3 — Contradictory digest claims

**Location** — [Fix note:120](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L120), conflicting with lines 109–111 and 122.

**Invariant** — Verification documentation must distinguish the digest supplied locally from the independently retained digest currently enforced by CI.

**Lens** — 6 (Authority), 10 (Evidence), 11 (Document consistency).

Line 120 states that both consumers use the same digest. The note elsewhere correctly records that CI retains the previous digest.

I independently verified both outcomes against the current manifest.

| Expected digest | Result |
|---|---|
| New `d458d4bf…fb31` | PASS — 339 files |
| Previous `7dbfb432…163e` | FAIL — exit 1 |

**Failure scenario** — An operator reads lens 4 as confirmation that local and CI verification already use identical authority records and incorrectly expects hosted CI to accept the candidate.

**Required correction** — State that both consumers use the same verification mechanism, with different expected digests until synchronization.

**Adjacent variants** — All five CI job definitions, their before/after checks, missing variables, stale variables and post-synchronization verification.

### P3 — R2 responses omit their own eleven-lens tables

**Location** — [Fix note:186–193](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L186).

**Invariant** — Every finding response must independently document its invariant, sibling sweep and eleven reasoned lens dispositions, including documentation-only findings.

**Lens** — 4 (Every path), 11 (Document consistency).

The three R1 responses now contain complete tables. Both newly added R2 responses contain only an invariant, correction and sibling sweep. Line 193 treats their documentation-only scope as sufficient justification for omission. The repository rule provides no such exemption.

**Failure scenario** — A subsequent review accepts a response that claims universal per-finding coverage while its own findings remain outside that coverage. The digest contradiction above illustrates an issue an explicit consistency check could have caught.

**Required correction** — Add individual eleven-lens tables for both R2 findings. Keep operational gates pending in the reasons and use the repository-prescribed disposition vocabulary.

**Adjacent variants** — Self-found findings, documentation-only corrections, subsequent review responses and shared tables that lack finding-specific dispositions.

## Independently verified

| Check | Result |
|---|---|
| Branch, HEAD and four-commit ancestry | Pass |
| `2f8bbd4b` documentation-only scope | Pass |
| Three moved test bodies byte-identical | Pass |
| Preserved parametrized case count | 147 + 3 = 150 |
| Manifest verification | **Pass — 339 files** |
| Selector and hash changes | One addition, three refreshes, zero removals |
| Profile calibration | 106,905 → 107,000 → 149,800 ms |
| Native-probe calibration | 62,098 → 62,100 → 86,940 ms |
| G2 calibration | 24,800 → 34,720 ms |
| G1 discovery, tolerance and 43,000 ms probe | Confirmed in source |
| Three R1 eleven-lens tables | Present |
| LF normalization and `git diff --check` | Pass |
| Fresh dual-interpreter 3B | Intentionally pending |
| CI variable synchronization | Intentionally pending |

Historical timing and suite results remain reported evidence. I did not rerun those suites or independently inspect the live CI variable. Graphify failed to launch under sandbox restrictions, and the escalation request failed, so I used direct Git inspection.

**Recommendation:** Correct the two documentation findings. No scheduling-code changes or additional reseal are indicated. Preserve the planned 3B → CI synchronization order.

Read-only review completed. No files or CI variables changed.