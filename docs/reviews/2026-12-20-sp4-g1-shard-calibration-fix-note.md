# SP4 G1 fix note: shard cost calibration and seven Windows partitions

Date: 2026-12-20. Base: `819ae93d` (bytecode snapshot fix, Codex R7 approved).
Owner decisions (2026-12-20): "Hiệu chỉnh trọng số" (recalibrate weights), then
"Tăng lên 7 partition" (raise Windows CI from six to seven partitions). The
300 s per-worker job budget and every per-test deadline are unchanged.

Revision history:
- R0 `fadafa49`.
- R1: this revision, answering `docs/reviews/2026-12-20-sp4-g1-codex-r1-review.md`.

## Finding

3B at `819ae93d` failed on Python 3.11 and 3.14 only in partition 2/6.

- Its shard 3 ran out of time with no failing test (474 of 931 outcomes, no JUnit).
- The job took 300.28 s and 300.27 s, and the serial phase never started.
- Every other partition, the aggregate inputs, the benchmark and the seal before and after passed.

## Measurements (reference calibration)

**Provenance.** Commit `819ae93d` on local Windows, Python 3.11.9 and 3.14.3. Sources:
- the JUnit of the 3B run of all six partitions, both the parallel shards and the serial phase;
- a deadline-free rerun of partition 2/6, with its four shards running concurrently as the gate runs them;
- its single serial node, run alone (the 3B run timed out before its serial phase).

All 926 parallel tests of the rerun passed.

**Format.** Per file and per phase, the summed JUnit time is taken as the maximum of the two Pythons, rounded up to 100 ms, together with the collected case count after `split_serial`.
- The data covers all 263 test files.
- It is committed as `REFERENCE_CALIBRATION` in `tests/architecture/test_sp4_remed_e_gate_f19.py`.

| Partition 2/6 rerun shard | 3.14 | 3.11 | Heaviest file |
|---|---|---|---|
| 0 | 146 s | 129 s | `test_apply_journal_crash_matrix.py` |
| 1 | 226 s | 200 s | `test_sp4_remed_d_m2.py` (alone) |
| 2 | 136 s | 136 s | `test_kernel_send_attempts.py` |
| 3 | 308 s | 342 s | `test_sp4_review_host_profile.py`: 177 s (3.14), 215 s (3.11) |

`test_sp4_review_host_profile.py` was weighted at 43 000 ms. That weight came from hosted CI run 49292823871,
where 14 of the file's tests failed fast, so it never measured the file's real duration.

## Invariant

Every scheduling cost estimate, as the gate actually computes it (heavy table or default per-case cost, serial
table or default), stays at or above the trusted reference measurement of its file, minus a stated noise tolerance
of 2 s. Every test file the gate schedules has a reference measurement.

## Fix

1. **Estimates cover the reference (`scripts/gate.py`).** Every parallel or serial estimate more than 2 s below
   its reference now carries the reference value.
   - 17 parallel weights changed. Among them, `host_profile` went from 43 000 to 215 400 ms.
   - R1 added `test_t8_review_p01_wrapped_paths.py` (6 260 → 8 300 ms), found by the full dataset.
   - One serial weight changed: `test_kernel_crash_recovery.py`, 5 100 → 10 300 ms (R1).
   - Estimates above their reference were left as they are. They are hosted windows-2022 values, and local
     timings are no evidence that hosted runs are faster.
2. **Wheel prefix multiplier removed (R1).**
   - **Before:** the 15 wheel suites carried an artificial 1.62× multiplier (Stream E, `3227a47f`), and R0 raised
     it to about 1.735×. Its only purpose was to keep a unit test's `wheel_shard_indices == [0, 1]` on a synthetic
     inventory.
   - **Now:** each wheel suite carries max(its hosted duration, i.e. the Stream E value ÷ 1.62, and its reference
     measurement).
   - The wheel shard prefix is whatever `_wheel_shard_count` derives from those estimates. With current
     estimates that is one shard.
   - **Test change:** the contract test now states the minimal-prefix rule independently and checks it on two
     inventories: one case per file, and the reference parallel case counts. It no longer pins two shards.
3. **Seven Windows partitions (`.github/workflows/ci.yml`).**
   - Worker matrix `0..6`; `--partition <i>/7`.
   - A seventh aggregate download (`part-6`).
   - `--partition-count 7`.
   - The closure plan's 3B commands (main checkout,
     `docs/superpowers/plans/2026-12-20-sp4-final-closure.md`) were updated to `0..6`, `/7` and `--partition-count 7`.
   - macOS stays at two partitions.

### Schedule prediction

**Model.** Job time = fixed steps (about 61 s: uv sync, collect, mypy, ruff,
lint-imports, preflight) + slowest shard (the sum of reference times on that shard)
+ about 8 s session overhead + the serial estimate.

**Observed bias.** On the old layout the model predicted:

| Old partition | Predicted | Measured |
|---|---|---|
| 1/6 | 242 s | 218 s / 238 s |
| 3/6 | 268 s | 256 s / 260 s |
| 0/6 | 242 s | 227 s / 228 s |
| 2/6 | 410 s | timed out |

So it ran about 10–15 s high. This rests on three completed partitions and is an observation, not a safety margin.

**Prediction for this revision**, seven partitions and per-Python reference times:

| Partition | 3.11 | 3.14 |
|---|---|---|
| 0 | 224 s | 239 s |
| 1 | 271 s | 295 s |
| 2 | 268 s | 264 s |
| 3 | 223 s | 229 s |
| 4 | 248 s | 251 s |
| 5 | 220 s | 242 s |
| 6 | 283 s | 245 s |

- Partition 1 holds `test_sp4_remed_d_m2.py` alone in its shard, with no serial phase.
- Partition 6 holds `host_profile` alone in its shard (215 s on 3.11).

## Residual risk (not closed by this change)

- **`test_sp4_remed_d_m2.py` alone takes about 227 s on 3.14.**
  - Its partition is predicted at about 295 s. Even at the observed bias it leaves only about 10–15 s,
    which ordinary timing variation can consume.
  - The partition count does not change this floor.
  - Closing it would require splitting the file or a measured threshold under the
    budget policy. Either needs an owner decision.
- **Hosted windows-2022 timing of `host_profile` is unmeasured.** 3C will produce the first hosted measurement.
- **The macOS two-partition layout changed with the new estimates.** It is not measured locally.
- **Over-estimates are not free.** A raised estimate raises a partition's apparent fill. That can stack small
  files onto a shard that holds a large file accurately estimated, which is the mechanism behind the R0
  six-partition prediction. A future recalibration must re-run the schedule prediction, not only the oracle.
- **A new test file needs measuring before it is scheduled.** The oracle fails until its reference entry is added.

## Sibling sweep

- Parallel estimates (`_HEAVY_FILE_COST_MS` and the default per-case cost): all 263 files were compared through
  `_estimated_file_cost_ms` with the reference case counts.
- Serial estimates (`_SERIAL_FILE_COST_MS` and the default serial cost): every file with serial cases was compared
  through `_estimated_serial_cost_ms`. R0 compared only partition totals and missed `test_kernel_crash_recovery.py`,
  which R1 fixes.
- Wheel suites: no longer inflated. Their estimates cover their reference measurements. Some measure locally above
  their hosted value (`doctor_fix`, `doctor_cli`, `sp2_i2_wheel_compat`, `kernel_native_receipt_contract`,
  `kernel_shim`, `i3_wheel_e2e`, `t9_benchmark_scratch`), and those carry the measurement.
- Unpartitioned local plan (`shard_files(all, 4)`): the contract test checks it on two inventories.
- Partitioned plans (Windows `/7`, macOS `/2`):
  - the Windows plan has a prediction (above);
  - the macOS plan stays structurally valid under the F19 partition tests, with no timing evidence.
- `partition_files` and `run_gate` explicit shards and cpu-count independence: the F19 tests pass unchanged.
- Workflow contract `test_ci_three_jobs_workflow_contract`: pins seven worker partitions, `/7`,
  `--partition-count 7` and seven download steps.
- Aggregate validation (`scripts/gate.py:2738–2760`): rejects a wrong count, a missing partition and a duplicate
  partition. No executable path assumes six (grep over `scripts/`, `src/`, `tests/`, `.github/`).
- Historical documents (`docs/notes/2026-12-10-sp4-remediation-ledger.md`,
  `docs/notes/2026-12-14-sp4-6-reacceptance-signoff.md`) record six partitions as history and are left as they are.
- Seal: `ci.yml`, `gate.py` and both test files are task9 selectors, so the seal and the CI variable target change.
  The reseal follows review.

## Lens table

| # | Lens | Status |
|---|---|---|
| 1 | Crash between two durable steps | not applicable: scheduling data and CI topology; no durable state |
| 2 | Restore, rollback and migration rewind state | not applicable: no stored state; rollback is a revert of four files |
| 3 | Old binaries, old data, version fences | holds: worker receipts carry their partition count; aggregate rejects a count mismatch |
| 4 | Every path to the same invariant | fixed here: parallel table, default per-case cost, serial table, default serial cost, wheel suites, unpartitioned and partitioned plans; the oracle reads the effective estimate functions |
| 5 | Concurrency, shutdown and cutoffs | fixed here: references measured with four shards concurrent, as the gate runs them; budget and per-test deadlines unchanged |
| 6 | Authority, identity and scope | not applicable: no identity or authority surface |
| 7 | Fail closed at limits and on the unknown | fixed here: a test file without a reference entry fails the oracle; an estimate without local evidence keeps its hosted value; the d_m2 floor is stated, not assumed safe |
| 8 | What actually left, and to whom | not applicable: nothing is sent; CI artifacts gain one partition upload |
| 9 | The world outside the daemon | holds, with residual risk: hosted windows-2022 and macOS timings are unmeasured |
| 10 | Evidence and oracles | fixed here: the full-dataset oracle and an independent wheel-prefix rule, each with mutation probes (see Verification) |
| 11 | The document agrees with itself | fixed here: tolerance stated in the invariant; over-estimation risk and the bias stated as observations; plan, workflow contract comment and gate comments name seven partitions and the removed multiplier |

## Response to Codex R1

| Finding | Invariant | Response |
|---|---|---|
| P2-01: the oracle protects only the 16 raised entries (lowering `d_m2` to 43 000 ms passed) | Every scheduling estimate covered by calibration stays consistent with its trusted reference measurement | Fixed. `REFERENCE_CALIBRATION` holds all 263 files with provenance, parallel and serial times and case counts. `test_shard_cost_estimates_cover_the_reference_measurements` checks `_estimated_file_cost_ms` and `_estimated_serial_cost_ms` with `REFERENCE_TOLERANCE_MS = 2_000`, and requires the reference file set to equal the test files on disk (deleted, renamed and new files). In-test mutations: `host_profile` or `d_m2` at 43 000 ms, either entry deleted, and serial crash-recovery back at 5 100 ms are all rejected. The dataset also found two further low estimates, fixed above. |
| P2-02: the wheel multiplier satisfies a synthetic-inventory contract that can diverge from execution | A scheduling contract that protects the gate must evaluate a representative inventory | Fixed by removing the multiplier, not by tuning it. Two wheel shards were a consequence of estimates, not an operational requirement: the documented rule is the minimal prefix. The contract states that rule independently (not via `_wheel_shard_count`) and checks it, with load balance, overflow, I/O stagger and top-2 non-wheel spread, on the synthetic and the reference inventories. The top-2 wheel spread applies when the prefix has two or more shards. |
| P3-01: the fix note overstated the guarantees | The documented guarantee matches the measurement policy and the evidence | Fixed. The invariant names the 2 s tolerance. The note separates estimates from observed durations, records that over-estimation can stack files onto a heavy shard, and states the prediction bias as an observation on three partitions. |

Adjacent variants named by Codex, and where they stand:
- Covered by the oracle: deleted or renamed entries, default-cost fallback, mixed serial/parallel files, and a new expensive suite (it must be measured first).
- Covered by the oracle only once it is in the dataset: a future failed-fast measurement. The oracle rejects it if it lowers an estimate below the reference.
- Covered by both inventories: wheel setup overhead, serial exclusion, parameterized suites, and additional unweighted files.
- Seven-partition Windows has a prediction.
- Two-partition macOS has no timing evidence (residual risk).

## Self-review of the added surface

- The tolerance is one global 2 s. The largest per-file spread between Pythons is 38 s (`host_profile`), and the
  reference already takes the maximum, so the tolerance only absorbs rounding and run noise.
- The reference is local Windows. It is a floor, never a ceiling: estimates above it stay as they are.
- `reference_parallel_inventory()` is imported lazily in `test_gate_receipt.py` to avoid a circular import (the F19
  module imports helpers from `test_gate_receipt`).

## Verification

- `tests/architecture`: 398 passed, 4 skipped on 3.14 and 3.11.
- `ruff check src tests scripts`: clean.
- `mypy` with `--platform` win32, linux and darwin (684 files): clean.
- lint-imports: 2 kept, 0 broken.
- Mutation probes run on the gate code:

  | Mutation | Test that fails |
  |---|---|
  | Parent `819ae93d` weights | the calibration oracle |
  | `_wheel_shard_count` always using every shard | the wheel contract |
  | Serial crash-recovery back at 5 100 ms | the calibration oracle |

- 3B at the resealed commit follows the Codex review.
