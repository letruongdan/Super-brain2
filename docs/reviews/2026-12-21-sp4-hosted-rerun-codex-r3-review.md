# Round 3 — Approve with documentation nits

Reviewed `b6ef9bf7..2eb401e5` on `sp4_review_promotion` against all 11 review lenses.

**0 P1 · 0 P2 · 2 P3**

The redesign closes the previous evidence-identity findings within the owner's accepted scope. Neither remaining finding blocks approval.

## Previous findings

| Finding | Verdict |
|---|---|
| R1-F1 — Complete attempt inventory | Closed |
| R1-F2 — Duplicate shard measurements | Closed |
| R1-F3 — Revision-specific split attribution | Closed |
| R2-F1 — Renamed duplicate attempts | Closed |

The digest binds relative paths to file contents. Replacing a slower attempt with a faster attempt under the original directory name changes the digest. The script also parses the same bytes it hashes.

## Remaining findings

### R3-F1 — P3 — Exact-match claim exceeds comparison scope

[Fix note, lines 272 and 336](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L272)

- **Invariant:** The stated verification guarantee must match the set of entries actually compared.
- **Lenses:** 10 — Evidence and oracles. 11 — Document consistency.
- **Failure scenario:** An additional gate weight outside the parallel reference set survives comparison. I reproduced exit 0 with an extra entry.
- **Adjacent variants:** Serial-only weights, unexpected table entries and reference membership changes.

The current 265 parallel weights are correctly scoped. The 266th entry is serial-only and remains unchanged at zero.

**Recommendation:** Describe exit 0 as exact agreement for the 265 parallel weights.

### R3-F2 — P3 — Digest verification order is overstated

[Fix note, lines 260 and 309–334](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L260)

- **Invariant:** Documentation must accurately describe when evidence validation occurs.
- **Lens:** 11 — Document consistency.
- **Failure scenario:** A fourth-run digest mismatch occurs after arithmetic and fallback output from earlier runs. I reproduced this behavior.
- **Adjacent variants:** Second-run and third-run mismatches, partial diagnostic output.

The script correctly exits unsuccessfully before producing a successful comparison.

**Recommendation:** State that each run's digest is verified before processing that run.

Both findings can be resolved through wording alone. No additional validator or protection mechanism is warranted.

## Verified successfully

| Check | Result |
|---|---|
| Digest rejection of altered, missing, copied and additional evidence | 8/8 synthetic probes passed |
| Per-attempt sums and maxima | Pass |
| Interpreter-specific hosted fallback using largest local sum × 1.35 | Pass |
| Pre-split and post-split attribution | Pass |
| Reference floor and rounding to 100 ms | Pass |
| Gate weights | 266 retained, 121 increased, zero decreased |
| Scheduling floor | All 28 entries match |
| Artifact overwrite | All 18 uploads |
| Partition wiring | Ubuntu 2, Windows 11, macOS 3 |
| Focused contract cases | 13/13 passed |
| 300-second budget and per-test deadlines | Unchanged |
| `git diff --check` | Pass |

## Verification boundaries

I independently exercised the embedded reconstruction script using synthetic evidence in memory. I did not replay the complete four-run dataset, independently establish the 111 fallback count, reproduce all 42 owner-reported negative cases or validate the predicted hosted timings.

Normal pytest initialization required a writable lock, so I executed the focused contract functions directly. Graphify's launcher also failed in the sandbox.

No files were modified. No reseal, 3B, push or CI variable update was performed.

**Approval granted for the reviewed range.** The remaining documentation nits do not require another calibration redesign. Hosted performance and actual rerun behavior remain subject to subsequent verification.
