# Round 3 — Request changes

Reviewed `7a7212f6` on `sp4_review_promotion`, including the archived R2 review, commit diff, response notes and all 11 review lenses. Read-only throughout.

**No P1 findings. Two P2 findings and one P3 finding remain.**

| Previous finding | Round 3 verdict |
|---|---|
| R2-F1 — CI execution contract | Partially closed · P2 |
| R2-F2 — Calibration reproducibility | Partially closed · P2 |
| R2-F3 — Exact scheduling floor | Exact comparison fixed, coverage gap · P3 |
| R2-F4 — Timing consistency | Closed |

## R3-F1 — P2 — CI contract still accepts disabled or ineffective validation

**Location** — [test_gate_receipt.py:1683–1695](tests/architecture/test_gate_receipt.py#L1683)

**Invariant** — Every declared acceptance job must execute its required validation, propagate failures and publish evidence from the intended directory.

**Lenses** — 4, 7, 9, 10.

I ran the workflow contract, platform wiring, evidence-upload and seal assertions against in-memory mutations.

| Mutation | Result |
|---|---|
| Unmodified workflow | Pass |
| Aggregate job-level `continue-on-error: true` | Survived |
| Aggregate step with quoted `'if': ${{ false }}` | Survived |
| Additional `--evidence-dir "$ev-other"` argument | Survived |
| Aggregate upload redirected to `gate-evidence/other` | Survived |
| Aggregate `exit $code` changed to `exit 0` | Survived |
| Harmless comment inside `strategy` | Incorrectly rejected |

**Concrete failure** — An aggregate command can reject a worker receipt, record its failure and subsequently return zero. Every inspected contract assertion still passes.

The upload check also accepts a subdirectory because it uses substring containment. The condition regex misses quoted YAML keys, and the soft-failure check examines steps only.

**Correction** — Validate effective job and step properties, exact upload destinations, command arguments and exit propagation. After three rounds of the same defect class, I recommend replacing the accumulating textual guards with one structured workflow contract.

**Adjacent variants** — Job-level conditions, quoted keys, alternate YAML formatting, duplicate arguments, suppressed command failures, renamed download steps and legitimate strategy comments.

The committed workflow itself passed the inspected assertions. This finding concerns regression protection.

## R3-F2 — P2 — Missing hosted JUnit is still treated as proof of timeout

**Location** — [hosted-budget fix note:146–178](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L146)

**Invariant** — An estimated measurement requires positive evidence that the affected file belonged to a timed-out shard.

**Lenses** — 4, 6, 7, 9, 10, 11.

The current classification is effectively:

```python
if hshards < SHARDS:
    timed_out_files |= hfiles - set(hm)
```

This establishes that a report is absent. It does not establish why it is absent.

I executed the embedded script with synthetic in-memory inputs covering all 265 computed files, both interpreters and all required partitions.

| Input | Weights emitted | Fallbacks | Example weight |
|---|---:|---:|---:|
| Complete inputs | 265 | 0 | 100,000 ms |
| One hosted XML omitted without a timeout | 265 | 10 | 135,000 ms |

**Concrete failure** — An incomplete artifact extraction silently changes ten measurements into estimates. The script exits successfully despite having no timeout evidence.

The available historical worker receipts demonstrate that shard timeout reasons and recorded JUnit evidence can be inspected independently.

**Correction** — Require explicit timeout evidence from the corresponding worker receipt and establish the affected shard membership. Verify the expected shard identities and recorded reports before accepting measurements.

**Adjacent variants** — Partial downloads, wrong shard indices, duplicated reports, truncated testcase inventories, mixed revisions, zero-duration measurements and missing testcases from an otherwise present file.

The improved directory validation and measured-zero handling are correct. The timeout classification remains insufficient.

## R3-F3 — P3 — Floor membership can silently shrink

**Location** — [test_sp4_remed_e_gate_f19.py:673–715](tests/architecture/test_sp4_remed_e_gate_f19.py#L673), [727–734](tests/architecture/test_sp4_remed_e_gate_f19.py#L727)

**Invariant** — Every budget-critical scheduling file must retain independent floor coverage.

**Lenses** — 4, 7, 10.

The exact comparison and boundary self-checks now work. However, every boundary iteration derives its membership from `HOSTED_SCHEDULING_FLOOR` itself.

I reproduced the following combined mutation:

- Remove `test_doctor_fix.py` from the floor table.
- Reduce its production weight from 135,900 ms to 134,900 ms.
- Run the floor oracle and G1.

**Both passed.**

**Concrete failure** — A calibration refresh accidentally drops a critical floor row and restores that file's standalone weight. The documented 24-file protection silently becomes 23-file protection.

**Correction** — Independently assert the expected critical-file membership, including the reviewed baseline, before evaluating individual floors.

**Adjacent variants** — Deleted non-split rows, newly critical files, renamed files and simultaneous membership and weight reductions.

## Verified closures

- **R2-F4 closed.** The measured maxima of 104.091 s and 100.612 s agree with the revised opening description. The 109 s figure is explicitly historical.
- The split weights round correctly to 140,600 ms and 135,900 ms.
- The unmodified CI contract passed for Ubuntu, Windows and macOS.
- The exact scheduling-floor test passed with all 24 current rows, including its new boundary self-checks.
- The calibration script distinguishes measured zero from absence and rejects missing attempt directories.
- No reviewed files were modified.

I did not independently regenerate the committed table from the original paired JUnit archives or rerun the full platform suites. The reconstruction counterexample used synthetic inputs. The repository's Graphify launcher and virtual-environment launcher were blocked, so executable checks used system Python 3.14 with the project's installed packages.

**Keep reseal, 3B and the CI variable update pending until both P2 findings are resolved.**