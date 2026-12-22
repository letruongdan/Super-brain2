# Round 4 — Request changes

Reviewed `c2dba495` on `sp4_review_promotion`, including the commit diff, archived R3 review, response notes and all 11 review lenses.

**No P1 findings. Two P2 findings and two P3 findings remain.**

| Previous finding | Round 4 verdict |
|---|---|
| R3-F1 — CI execution contract | Original mutations closed. Job-list gap remains |
| R3-F2 — Calibration reproducibility | Original missing-XML case closed. Evidence validation gaps remain |
| R3-F3 — Floor membership | **Closed** |

## R4-F1 — P2 — Reconstruction accepts measurements explicitly reported as incomplete

**Location** — [hosted-budget-fix-note.md:155–165](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L155), [188–193](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L188)

**Invariant** — A measured scheduling weight must derive from complete execution of the expected testcase inventory.

**Lenses** — 4, 7, 10, 11.

The reconstruction accepts any non-null exit code with a matching JUnit digest. Its subsequent coverage check establishes only that each named file contributed at least one testcase.

The gate itself detects incomplete inventories at [gate.py:1638–1639](scripts/gate.py#L1638). Reconstruction ignores that evidence.

I reproduced this with synthetic receipts covering both interpreters, all partitions and all 265 emitted weights.

| Input | Emitted weights | Example weight |
|---|---:|---:|
| Complete inventory | 265 | 150,000 ms |
| Missing testcase, matching digest, exit 1 and explicit inventory mismatch | 265 | 100,000 ms |

**Concrete failure** — A worker terminates early after executing some cases from every scheduled file. Its genuine receipt reports the incomplete inventory. Reconstruction nevertheless treats the partial measurements as complete.

**Correction** — Reject incomplete shard inventories and unsuccessful execution outcomes that invalidate timing measurements. Preserve the explicit timeout exception separately.

**Adjacent variants** — Fail-fast execution, interrupted collection, duplicate testcase IDs, incomplete parametrizations, unexpected outcomes and runner errors.

## R4-F2 — P2 — Hosted evidence is internally consistent but unbound to its designated revision

**Location** — [hosted-budget-fix-note.md:125–146](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L125), [194–196](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L194), [222–223](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L222)

**Invariant** — Calibration inputs must belong to the designated measurement source and revision.

**Lenses** — 4, 6, 9, 10, 11.

The script pins local receipts to `cf4541dd`. Hosted receipts need only agree with one another.

The documented hosted revision is `3f7e41e06849f17dc9721c02d84ea26aaffa318f`.

I supplied a synthetic hosted set consistently reporting the local revision, with matching interpreter, partition, command and JUnit evidence. Reconstruction emitted all 265 weights successfully.

**Concrete failure** — A complete extraction from the wrong seven-partition run is placed under the expected hosted directory names. Reconstruction silently produces a different calibration.

This requires no receipt forgery.

**Correction** — Pin the hosted revision independently and validate the expected Windows platform. Bind the run identity too where available.

**Adjacent variants** — Entirely wrong revision, wrong platform, local evidence copied into hosted layout, and different attempts sharing one commit.

## R4-F3 — P3 — Additional jobs can evade the six-job contract

**Location** — [test_gate_receipt.py:1634–1638](tests/architecture/test_gate_receipt.py#L1634), [1661–1665](tests/architecture/test_gate_receipt.py#L1661)

**Invariant** — The workflow must contain exactly the six reviewed gate jobs.

**Lenses** — 4, 7, 9, 10.

I inserted the following immediately after `jobs:`, before the first canonical worker.

```yaml
  'extra':
    runs-on: ubuntu-latest
    steps:
      - run: echo extra
```

I also tested an unquoted key with an inline comment.

```yaml
  extra: # diagnostics
    runs-on: ubuntu-latest
    steps:
      - run: echo extra
```

**Both survived** the canonical comparison, job-list check, earlier workflow contract, platform wiring, upload assertions and seal-order test.

The job-list regex recognizes only unquoted keys followed by whitespace. The canonical comparison starts at the first expected job, leaving the preceding content unchecked.

**Correction** — Compare the complete rendered `jobs:` body against the complete canonical body, including the region before the first job. This also removes the need for a separate partial job-key parser.

**Adjacent variants** — Quoted identifiers, inline comments, flow-style job definitions and additional content preceding the first recognized job.

## R4-F4 — P3 — Timeout classification ignores contradictory manifest evidence

**Location** — [hosted-budget-fix-note.md:147–158](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L147)

**Invariant** — An absent JUnit may justify fallback only when the receipt also establishes that the report was absent at evidence capture.

**Lenses** — 4, 6, 7, 9, 10.

The timeout branch checks the exit code, timeout reason and extracted file's absence. It never checks whether the receipt manifest contains that JUnit.

The gate attempts to capture reports even after timeouts at [gate.py:1624–1634](scripts/gate.py#L1624), recording existing report bytes at [gate.py:1543](scripts/gate.py#L1543).

| Synthetic input | Result |
|---|---|
| Timeout, no XML, no manifest entry | Fallback accepted |
| Timeout, missing XML, manifest contains its digest | **Fallback also accepted** |

**Concrete failure** — A timed-out worker writes a report before termination. The gate records its digest, but extraction loses the XML. Reconstruction classifies the incomplete extraction as an ordinary report-free timeout.

**Correction** — Require both physical absence and manifest absence for the documented report-free timeout exception.

**Adjacent variants** — Manifest-only reports, unexpectedly present reports, partial timeout reports and inconsistent shard evidence.

## Verified closures

- All six unmodified jobs match the canonical templates.
- The aggregate exit-propagation mutation fails.
- A harmless strategy comment passes.
- An exited shard missing its XML is rejected.
- A genuine report-free timeout receives the documented fallback.
- The independent 24-file floor membership check passes.
- Removing `test_doctor_fix.py` and reducing its weight to 134,900 ms now fails.
- Adding an unreviewed 60,000 ms heavy-table entry fails.
- The existing exact floor boundary self-checks pass.

The canonical template is a substantial improvement. I found no remaining defect in the reviewed parallel floor membership mechanism.

**Verification scope:** Read-only inspection and in-memory mutation execution using system Python 3.14 with project dependencies. Graphify's launcher failed, so I used direct source inspection. I did not inspect the untracked artifact directories, regenerate the historical calibration from original archives, or rerun the complete platform suites. No reviewed files were modified.

**Keep reseal, 3B and the CI variable update pending until both P2 findings are resolved.**