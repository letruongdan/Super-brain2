# Round 2 — Request changes

Reviewed `b6ef9bf7..728c8de8` on `sp4_review_promotion` against all 11 review lenses.

**0 P1 · 1 P2 · 0 P3**

| Round 1 finding | Status |
|---|---|
| F1 — Complete attempt inventory | **Partially fixed** |
| F2 — Unique shard measurements | Closed |
| F3 — Revision-specific split attribution | Closed |

## R2-F1 — P2 — Renamed duplicate attempts bypass inventory validation

[Fix note, lines 343–355](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L343) · [Receipt producer, line 1853](scripts/gate.py#L1853)

**Invariant.** Every expected artifact must contribute its own distinct worker attempt, identified by the original receipt.

**Lenses.** 6 — Authority, identity and scope. 9 — External filesystem. 10 — Evidence and oracles.

**Concrete failure scenario.** Preserve all 21 expected artifact directories. Replace the contents of the slower Windows 3.11 partition 3 attempt with the faster attempt’s receipt and JUnit, retaining distinct extraction directory names.

The script checks the extracted directory basename against `run.seen` but never compares it with `r["evidence"]["attempt_dir"]`. The original attempt identity is already available in the historical receipt.

I reproduced this using the embedded script and a synthetic 21-artifact inventory.

| Input | Result | Partition maximum |
|---|---|---:|
| Original distinct attempts | Accepted | 7,000 ms |
| Attempt 1 missing | Rejected | — |
| Attempt 2 missing | Rejected | — |
| Copied contents under distinct attempt names | **Accepted** | **2,000 ms** |

This silently drops the slower measurement despite the complete directory inventory.

**Required correction.** Validate the extracted attempt basename against the receipt’s original Windows attempt basename and enforce uniqueness using that receipt-derived identity.

**Adjacent variants.** Renamed duplicate attempts, mismatched receipt and extraction names, missing original attempt identity, case variants, and copied contents across the other rerun partitions.

## Verified successfully

- All 18 uploads retain `overwrite: true`.
- Canonical six-job workflow and exact partition wiring pass.
- Windows has eleven partitions. Ubuntu and macOS retain two and three.
- All 266 weights remain present, 121 increased and none decreased.
- The 28-file scheduling floor matches the gate weights exactly.
- Duplicate shard indices, overlapping files, mismatched JUnit membership, duplicate testcases and unexpected reports are rejected.
- Valid single-shard attempts remain accepted.
- Moved-function and timeout attribution correctly distinguish both pre-split and both post-split runs.
- The 300-second budget and per-test deadlines remain unchanged.
- All 13 directly executed workflow and scheduling contract cases passed.
- `git diff --check` passed.

## Verification boundaries

I exercised the reconstruction script in memory. I did not independently replay the complete four-run dataset or all 40 reported negative cases. The reported zero-difference reconstruction remains owner-provided evidence.

No files were changed. No reseal, 3B, push or CI variable update was performed.

**Hold approval until R2-F1 is closed and the corrected reconstruction still reproduces the committed weights exactly.**