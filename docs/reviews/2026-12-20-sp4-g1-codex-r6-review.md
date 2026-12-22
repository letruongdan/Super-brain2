# SP4 G1 — Independent review, Round 6

**Branch:** `sp4_review_promotion`
**HEAD:** `02ec8bee`
**Compared against:** `9978f112` and `819ae93d`

## Findings

**No P1, P2 or P3 findings.** Both R5 findings are closed.

| R5 finding | Status | Verification |
|---|---|---|
| P3-01 — Vacuous scan recorder | Closed | Exact scan lists require positive traversal evidence. |
| P3-02 — Ancestor substring false positives | Closed | Whole normalized paths eliminate substring matching. |

## Exact-path assertion

Reviewed `tests/architecture/test_sp4_remed_e_gate_f19.py:684–706` and `tests/architecture/test_gate_receipt.py:2538–2545`.

- **Non-vacuity.** The nested-link invocation must record exactly two ordinary directories. An empty recorder fails.
- **Ordering.** The fixture contains only one traversable child directory. Filesystem enumeration order cannot change the required parent-before-child sequence.
- **Windows.** Both sides use `normcase`, consistently handling case and separators.
- **POSIX.** Native case sensitivity and literal backslashes are preserved.
- **Linked root.** Its independent empty-list assertion requires rejection before scanning.
- **Symlink branch.** Both directory symlinks and Windows junctions are rejected before descent.

## Independent verification

Executed the actual regression test with an in-memory filesystem simulation on Windows Python 3.14.7, using both Windows and POSIX path semantics.

| Probe | Result |
|---|---|
| Windows ancestor containing `elsewhere` and `LINKED_SUITE` | PASS |
| Windows UNC path | PASS |
| POSIX ancestor containing both names and a literal backslash | PASS |
| Reversed directory enumeration | PASS |
| Recorder bypass mutation | Rejected |
| Immediate rejection mutation | Rejected |
| Prohibited nested scan mutation | Rejected |
| Linked-root scan mutation | Rejected |

All six path/order combinations passed. All 24 mutation combinations were rejected.

## Cumulative regression review

Against `819ae93d`, I independently verified:

- Calibration oracle passed across 263 reference files and 5,381 reference cases.
- Both CI workflow contract tests passed.
- Partition completeness, determinism and wheel distribution checks passed.
- Shard completeness checks passed for 1, 2, 4 and 7 shards.
- Seven-partition worker configuration, aggregate downloads and aggregate command agree.
- The main-checkout closure plan contains the documented seven-partition commands.
- `git diff --check` passed for both comparison ranges.

The R5 fix note accurately describes the implementation and its mutation coverage. I found no outstanding issue across the 11 review lenses.

**Evidence boundary:** Physical junction creation, native POSIX execution, Python 3.11, the complete architecture suite and hosted CI were not independently rerun. The remaining 3B execution and macOS timing risks remain separate acceptance gates.

No files were modified.

## Verdict: **Approve**