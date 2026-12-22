## Verdict — Request changes

Reviewed `1f66184f` on `sp4_review_promotion`, including the archived R1 review, both revised fix notes and the new executable oracles. Read-only throughout.

**No P1 findings. Two P2 and two P3 findings remain.**

| R1 finding | Round 2 result |
|---|---|
| F1 — Portable coverage | Closed |
| F2 — CI wiring contract | Partially closed · P2 |
| F3 — Calibration reproducibility | Partially closed · P2 |
| F4 — Scheduling floor | Partially closed · P3 |
| F5 — Documentation consistency | Partially closed · P3 |

## R2-F1 — P2 — CI contract still accepts missing execution

**Location:** [test_gate_receipt.py:1633–1662](tests/architecture/test_gate_receipt.py#L1633)

**Invariant:** Every required matrix cell must execute its worker and aggregate, with evidence flowing through the declared artifact paths.

**Lenses:** 4 — Every path, 7 — Fail closed, 10 — Evidence and oracles.

I reproduced all seven reported mutations. The new contract caught every one. I then tested five adjacent mutations against the new and existing workflow, evidence-upload and seal assertions.

| Additional in-memory mutation | Result |
|---|---|
| Add `if: ${{ false }}` to partition 1 download | Survived |
| Add `if: ${{ false }}` to aggregate validation | Survived |
| Add `if: ${{ false }}` to worker execution | Survived |
| Change worker `ev` assignment to `/other` | Survived |
| Exclude Ubuntu Python 3.11 partition 1 through `matrix.exclude` | Survived |

**Concrete failure:** An aggregate validation step can be permanently disabled while its command text, job dependencies, artifact names and expected commit remain intact. All inspected contract assertions still pass.

**Correction:** Validate effective matrix membership, execution-step conditions and the complete evidence-directory binding from producer command to upload. Reject unexpected matrix exclusions and inclusions.

**Adjacent variants:** Conditional downloads, skipped validation, redirected evidence, additional matrix cells, `continue-on-error` on acceptance steps and duplicate command arguments.

The current workflow itself has the expected wiring. This finding concerns regression protection.

## R2-F2 — P2 — Reconstruction silently accepts missing evidence

**Location:** [hosted-budget fix note:104–143](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L104)

**Invariant:** Calibration must distinguish an identified timed-out shard from absent, incorrectly located or incomplete measurement inputs.

**Lenses:** 7 — Fail closed, 9 — Outside world, 10 — Evidence, 11 — Document consistency.

The reconstruction script expects hosted directories matching `win3.11-*` and `win3.14-*`. The historical workflow at `3f7e41e0` names its artifacts `gate-worker-windows-${{ matrix.python }}-part-${{ matrix.partition }}`. The required directory transformation is undocumented.

I executed the embedded script with nonexistent local and hosted input directories.

| Result | Observed |
|---|---:|
| Computed entries returned | 265 |
| Entries differing from committed weights | 164 |
| Missing-input error | None |

**Concrete failure:** A reviewer supplies an incorrectly arranged artifact directory. The script silently substitutes estimates or standalone references and emits an apparently complete calibration table.

The `host.get(f)` condition also conflates a measured zero with missing evidence.

**Correction:** Document the exact extraction layout and local evidence location. Validate interpreter and partition coverage before calculating weights. Explicitly identify timed-out shards, distinguish zero from absence and reject missing required measurements.

**Adjacent variants:** Empty directories, missing interpreter, duplicate attempts, partial downloads, zero-duration cases and missing local fallback measurements.

The split-file arithmetic itself is now reproducible from the documented numbers.

## R2-F3 — P3 — The scheduling floor permits deterministic reductions

**Location:** [test_sp4_remed_e_gate_f19.py:705–727](tests/architecture/test_sp4_remed_e_gate_f19.py#L705)

**Invariant:** A pinned scheduling floor must reject estimates below its declared minimum.

**Lenses:** 7 — Fail closed, 10 — Evidence and oracles.

The new oracle inherits `REFERENCE_TOLERANCE_MS = 2_000` from the standalone measurement check.

I reduced **all 24 critical weights by exactly 2,000 ms each** in memory. Both the scheduling-floor test, including its self-check, and G1 accepted the mutation.

**Concrete failure:** A deterministic 48-second aggregate reduction in scheduling estimates passes the purported floor. `test_doctor_fix.py` can even fall from 135,900 ms to its standalone reference of 134,900 ms without detection.

**Correction:** Compare deterministic scheduling weights directly against their pinned floor. Retain measurement tolerance in G1. Add boundary mutations for `floor - 1`, `floor - 2,000` and simultaneous reductions.

**Adjacent variants:** Missing entries, references close to their scheduling weights, deleted floor rows and underestimated fallback costs.

## R2-F4 — P3 — Active split timing still contradicts the input table

**Location:** [hosted-budget fix note:25–26](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L25), [58–59](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L58)

**Invariant:** Active timing descriptions must agree with the identified measurements and aggregation rule.

**Lens:** 11 — Document consistency.

The opening fix description still states **109 seconds each by local in-gate maximum**.

| File | Documented local maximum | Correct calibrated weight |
|---|---:|---:|
| Original | 104.091 s | 140.600 s |
| Part 2 | 100.612 s | 135.900 s |

**Concrete failure:** A maintainer following the opening description calculates approximately 147.2 seconds for each half, reproducing the original R1 discrepancy.

**Correction:** Replace the 109-second statement with the measured maxima or identify it explicitly as a superseded planning estimate.

**Adjacent variants:** Historical multipliers, standalone versus in-gate timings and predicted versus observed durations.

## Verified closures and constraints

- **F1 closed.** The three early returns follow the portable assertions and precede the Win32-specific probe sections. The real-OS guard avoids the patched `sys.platform` problem. The r20 skip remains appropriately scoped.
- All seven original CI mutations were caught.
- The regenerated table has 266 entries with unchanged keys. Exactly 88 increased by 100 ms, and 178 remained unchanged.
- All 24 weights at or above 60 seconds match the independent floor table.
- G1 and the new floor self-check passed on the committed values.
- The G2 historical wording, platform skip condition and estimated-hosted-time qualification are corrected.
- The 300-second budget and per-test deadlines remain unchanged.

I applied all 11 review lenses. The remaining findings concern execution coverage, evidence integrity, oracle boundaries and documentation. I did not rerun the full Windows/POSIX suites or independently regenerate the table from the original JUnit archives.

**Keep reseal, 3B and the CI variable update pending until the two P2 findings are resolved.** No repository changes were made.