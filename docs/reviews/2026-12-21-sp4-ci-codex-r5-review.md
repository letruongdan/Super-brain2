# Round 5 — Request changes

Reviewed `20dde8d3` on `sp4_review_promotion`, including the archived R4 review, commit diff, response notes, historical gate implementation and all 11 review lenses.

**No P1 findings. One P2 and two P3 findings remain.**

| Previous finding | Round 5 verdict |
|---|---|
| R4-F1 — Incomplete measurements | Inventory mismatch closed. Exit classification remains incomplete |
| R4-F2 — Evidence identity | Revision and hosted platform pins fixed. Source and interpreter validation remain incomplete |
| R4-F3 — Six-job contract | Original extra-job mutations closed. Semantic normalization gap remains |
| R4-F4 — Timeout classification | **Closed** |

## R5-F1 — P2 — Hosted measurements survive explicit source and interpreter rejection

**Location** — [hosted-budget-fix-note.md:147–152](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L147), [161–175](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L161)

**Invariant** — Calibration measurements must originate from a verified source snapshot and the designated interpreter.

**Lenses** — 4, 6, 7, 9, 10, 11.

The reconstruction checks `requested_python`, `resolved_commit` and hosted `platform`. It ignores receipt-wide rejection reasons that establish those measurements are unreliable.

The historical gate explicitly detects source changes and interpreter mismatches in `3f7e41e0:scripts/gate.py` at lines 182–190 and 233–238.

I executed the embedded reconstruction against synthetic inputs covering both interpreters, every partition, all four shards and all 265 weights.

| Hosted input | Result | Example weight |
|---|---:|---:|
| Control | 265 weights | 999,000 ms |
| Explicit interpreter mismatch | **265 weights** | 999,000 ms |
| Explicit source identity change | **265 weights** | 999,000 ms |
| Explicit shard inventory mismatch | Rejected | — |

**Concrete failure** — A worker resolves the expected merge commit but its sealed checkout changes during execution. The gate records the source identity change and rejects the receipt. Reconstruction still incorporates its measurements because the rejection reason does not name a shard.

**Correction** — Validate the actual interpreter and source identity evidence independently of shard outcome. Reject missing, dirty, changed or unverified source evidence while preserving the intended exceptions for complete test failures and report-free timeouts.

**Adjacent variants** — Missing interpreter preflight, package imported outside the sealed checkout, dirty start or end, unavailable final source probe, mismatched tracked digest and inconsistent interpreter versions across partitions.

## R5-F2 — P3 — Any numeric exit code qualifies as a test-failure exit

**Location** — [hosted-budget-fix-note.md:172–181](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L172), [R4-F1 response](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L591)

**Invariant** — Only explicitly permitted execution outcomes may contribute measured scheduling weights.

**Lenses** — 4, 7, 10, 11.

The new exclusion uses the receipt's own exit code to construct the permitted reason.

```python
if shard_reasons - {f"phase pytest-shard-{k} exited with {s['exit_code']}"}:
```

Consequently, it permits every numeric exit code whose reason matches, including pytest internal errors.

I supplied exit code `3`, its matching phase reason and matching JUnit evidence. Reconstruction emitted all **265 weights**.

**Concrete failure** — Pytest encounters an internal error during session finalization after writing its testcase results. The receipt reports exit 3 without an inventory mismatch. Reconstruction accepts the timing as an ordinary test failure.

**Correction** — Explicitly permit exit `0` and the intended complete-inventory test-failure exit `1`. Reject other numeric statuses and inconsistent exit/reason combinations.

**Adjacent variants** — Interrupted execution, usage errors, no-tests-collected status, abnormal process termination and unknown exit codes.

## R5-F3 — P3 — Canonical normalization discards meaningful shell syntax

**Location** — [test_gate_receipt.py:1628–1630](tests/architecture/test_gate_receipt.py#L1628), [1661–1678](tests/architecture/test_gate_receipt.py#L1661), [ci.yml:66](.github/workflows/ci.yml#L66)

**Invariant** — Canonical workflow comparison must preserve every character that affects execution.

**Lenses** — 4, 7, 9, 10.

`_ci_significant()` strips trailing whitespace and removes full-line comments everywhere, including YAML literal `run: |` blocks.

I added a trailing space after the first Bash line-continuation backslash in the seal command.

```diff
-          python .verification/test_lock.py check \
+          python .verification/test_lock.py check \
```

The mutation survived the whole-section comparison, individual canonical job comparisons, platform wiring, upload assertions and seal-order test.

Bash now escapes the space instead of the newline. The following arguments no longer belong to the verification command.

A second mutation inserting a comment between the continuation and its arguments also survived the whole-section and seal-order checks.

Additionally, prepending `jobs: {}` before the workflow passed the new uniqueness assertion because `head` is never inspected. That is an invalid duplicate-key workflow, although the test claims to enforce a single `jobs:` key.

**Correction** — Preserve literal shell-block contents exactly. Restrict comment and whitespace normalization to YAML structural lines, and check the complete workflow for duplicate top-level jobs declarations.

**Adjacent variants** — Tabs after continuation characters, comments inside multiline commands, heredoc content, whitespace-sensitive shell literals and preceding duplicate jobs declarations.

## Verified closures

- The six unmodified canonical jobs pass.
- Quoted and inline-commented extra jobs preceding the first worker fail.
- A harmless leading jobs-section comment passes.
- An exited shard with an explicit inventory mismatch is rejected.
- A hosted receipt with the wrong platform is rejected.
- A genuine report-free timeout is accepted.
- A timeout with manifest-only JUnit evidence is rejected.
- A timeout with unexpected physical JUnit evidence is rejected.
- All four R4 response sections contain an invariant, sibling sweep and 11-lens table.

## Verification scope

Read-only inspection and in-memory mutation execution using Python 3.14 with project dependencies. Graphify's launcher failed, so I used direct inspection of the identified files.

I did not inspect the untracked artifact directories, regenerate the historical calibration from original archives, independently verify the GitHub merge metadata, or rerun the complete platform suites. No reviewed files were modified.

**Keep reseal, 3B and the CI variable update pending until R5-F1 is resolved.**