# Round 4 verdict — Changes requested

**0 P1 · 0 P2 · 1 P3**

Reviewed `76636be5` on `sp4_review_promotion`, including the complete fix note and all five specified commits.

## R3 closure assessment

| Finding | Verdict |
|---|---|
| R3-P3a — Contradictory digest claims | **Closed** |
| R3-P3b — Missing per-finding lens tables | **Partially closed** — all eight tables exist, but three dispositions still violate the prescribed vocabulary. |

## P3 — Nonconforming lens dispositions

**Location** — [Fix note:78](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L78), [83](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L83), [122](docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md#L122).

**Invariant** — Every finding must account for all eleven lenses using the repository-prescribed dispositions, with outstanding operational gates recorded in the reasons.

**Lenses** — 4 (Every path), 10 (Evidence), 11 (Document consistency).

The review-lens skill permits `holds`, `fixed here`, or `not applicable`. Of 88 lens rows, three use other values.

| Line | Current disposition |
|---|---|
| 78 | `pending` |
| 83 | `fixed here (structure), pending (timing)` |
| 122 | `pending (by design)` |

The new R2 and R3 tables comply individually. Their universal coverage claims at lines 224, 230–231 and 281–282 overlook these existing exceptions. R3 explicitly requested that pending operational gates remain in the reasons.

**Failure scenario** — A reviewer checks all eight tables against the repository rule and cannot accept three rows under the required vocabulary, despite the new responses claiming complete compliance.

**Required correction** — Normalize these three dispositions. Scope each reason to the documented structural correction or fail-closed behavior, preserving the pending timing and CI approval gates.

**Adjacent variants** — Self-found findings, external authority records, mixed structural/runtime dispositions and future documentation-only responses.

## Independently verified

| Check | Result |
|---|---|
| Branch, HEAD and five-commit ancestry | Pass |
| `76636be5` documentation-only scope | Pass |
| Three moved test bodies byte-identical | Pass |
| Parametrized case count | 147 + 3 = 150 |
| New digest `d458d4bf…fb31` | **Pass — 339 files** |
| Previous digest `7dbfb432…163e` | **Rejected — exit 1** |
| Empty expected digest | **Rejected — exit 1** |
| Manifest changes | One addition, three refreshes, zero removals |
| Profile, native-probe and G2 calibration | Pass |
| G1 discovery, tolerance and 43,000 ms probe | Confirmed in source |
| Five CI job definitions and ten seal checks | Confirmed |
| Eight individual eleven-lens tables | Present |
| Prescribed lens dispositions | 85/88 |
| LF normalization and `git diff --check` | Pass |

Historical timing and suite results remain reported evidence. I did not rerun those suites or inspect the live CI variable. Graphify failed to launch, and its escalation request failed, so I used direct Git inspection.

**Recommendation** — Correct the three documentation dispositions. No scheduling changes or additional reseal are indicated. Preserve the planned dual-interpreter 3B → CI synchronization order.

Read-only review completed. No files or CI variables changed.