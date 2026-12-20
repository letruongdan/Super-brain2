# SP4 G1 fix note: shard weights and seven Windows partitions

Date: 2026-12-20. Base: `819ae93d` (bytecode snapshot fix, Codex R7 approved).
Owner decisions (2026-12-20): "Hiệu chỉnh trọng số" (recalibrate weights), then
"Tăng lên 7 partition" (raise Windows CI from six to seven partitions). The
300 s per-worker job budget and every per-test deadline are unchanged.

## Finding

3B at `819ae93d` failed on Python 3.11 and 3.14 only in partition 2/6.

- Its shard 3 ran out of time with no failing test (474 of 931 outcomes, no JUnit).
- The job took 300.28 s and 300.27 s, and the serial phase never started.
- Every other partition, the aggregate inputs, the benchmark and the seal before and after passed.

## Measurements

Partition 2/6 was rerun at `819ae93d` with its four shards running concurrently, as
the gate runs them, but with no deadline. All 926 parallel tests passed.

| Shard | 3.14 | 3.11 | Heaviest file |
|---|---|---|---|
| 0 | 146 s | 129 s | `test_apply_journal_crash_matrix.py` |
| 1 | 226 s | 200 s | `test_sp4_remed_d_m2.py` (alone) |
| 2 | 136 s | 136 s | `test_kernel_send_attempts.py` |
| 3 | 308 s | 342 s | `test_sp4_review_host_profile.py`: 177 s (3.14), 215 s (3.11) |

**`test_sp4_review_host_profile.py` was weighted at 43 000 ms.**
- That weight came from hosted CI run 49292823871, where 14 of the file's tests
  failed fast, so it never measured the file's real duration.
- The sweep below compared every weight with the per-file JUnit time.
- Sources: the 3B JUnit of all six partitions on both Pythons, plus the partition 2 rerun.
- This covers 262 of 263 collected files. The missing one,
  `test_hook_deadline_gap.py`, is serial-only and is costed by
  `_SERIAL_FILE_COST_MS`.

## Fix

1. **Weights, raised only (`scripts/gate.py`).** Every file measured more than
   2 s above its weight now carries its measured maximum over 3.11 and 3.14,
   rounded up to 100 ms. There are 16 such files.
   - No weight was lowered. Lower local timings are not evidence about hosted
     windows-2022, where storage-heavy files run up to about 2× slower.
2. **Wheel prefix multiplier.** The higher non-wheel total raised the per-shard
   fair share, and `shard_files` then put all 15 wheel suites on shard 0.
   - Stream E (commit `3227a47f`, reviewed) used the same mechanism: a minimal
     multiplier on the wheel weights that keeps `wheel_shard_indices == [0, 1]`.
   - The minimal extra factor that satisfies every assertion of
     `test_gate_wheel_fixture_files_and_weights_stay_aligned_with_tests` is
     1.071×, about 1.735× overall. It was applied to all 15 wheel weights.
   - Each wheel weight still stays at or above its measured time.
3. **Seven Windows partitions (`.github/workflows/ci.yml`).**
   - Worker matrix `0..6`; `--partition <i>/7`.
   - A seventh aggregate download step (`part-6`).
   - `--partition-count 7`.
   - The closure plan's 3B commands (main checkout,
     `docs/superpowers/plans/2026-12-20-sp4-final-closure.md`) were updated to `0..6`, `/7` and `--partition-count 7`.
   - macOS stays at two partitions.

### Why weights alone were not enough

**Prediction model.** Job time = fixed steps (about 61 s: uv sync, collect, mypy,
ruff, lint-imports, preflight) + slowest shard + about 8 s session overhead +
serial phase.

**Validation on `819ae93d`.** The model was checked against the old layout:

| Old partition | Predicted | Measured |
|---|---|---|
| 2/6 | 410 s | timed out |
| 1/6 | 242 s | 218 s / 238 s |
| 3/6 | 268 s | 256 s / 260 s |

So it over-predicts by about 10 s.

**Six partitions with raised weights.** Partitions 1 and 2 were predicted at 307 s (3.11) and 306 s (3.14).
- Many weights are still hosted-calibrated and higher than local runs.
- So the partitions still look full at about 240 s per shard.
- `shard_files` then stacks small files onto the shard that holds a single 215–227 s file.

**Seven partitions.**
- The worst predicted job is 283 s (3.11) and 297 s (3.14), about 285 s after the model's bias.
- `host_profile` sits in a shard of about 200 s.

## Residual risk (not closed by this change)

- **`test_sp4_remed_d_m2.py` alone takes about 227 s on 3.14.**
  - Any partition holding it has a floor of about 61 + 227 + 8 ≈ 296 s predicted,
    about 286 s after bias, plus whatever serial work the partitioner adds to it.
  - The partition count does not change this floor.
  - Closing it would require splitting the file or a measured threshold under the
    budget policy. Neither is done here, and either needs an owner decision.
- **Hosted windows-2022 timing of `host_profile` is unmeasured.** 3C will produce the first hosted measurement.
- **The macOS two-partition layout shifts with the raised weights.** It is not measured locally.

## Invariant

A shard weight must never be below the measured wall time of its file, and the
partition plan must leave every worker's measured job time under the job budget.

## Sibling sweep

- `_HEAVY_FILE_COST_MS`: all 262 measured parallel files were compared.
  - 16 were raised.
  - The rest are within 2 s or over-estimated. Over-estimation is safe: it only loosens packing.
- `_SERIAL_FILE_COST_MS`: compared with the serial phase of the 3B runs.
  - Old partition 4: estimated serial 108 s, measured 68 s.
  - Old partition 5: estimated serial 66–70 s, measured 43 s.
  - Old partitions 0 and 1: about 10–12 s measured.
  - No serial estimate is below its measurement. Unchanged.
- `_estimated_file_cost_ms` default (`count * _DEFAULT_CASE_COST_MS`): every
  collected file without a table entry was measured. None is more than 2 s
  above its default.
- Unpartitioned local default (`shard_files(all, 4)`): covered by
  `test_gate_wheel_fixture_files_and_weights_stay_aligned_with_tests`.
  - Wheel on shards 0 and 1, load imbalance ≤ 5 000 ms, I/O stagger order.
  - It passes on both Pythons.
- `partition_files` / `run_gate` explicit shards and cpu-count independence:
  the F19 tests pass unchanged.
- Workflow contract `test_ci_three_jobs_workflow_contract`: now pins seven
  worker partitions, `/7`, `--partition-count 7` and seven download steps.
- Aggregate validation takes `--partition-count` as an argument. No other code
  path assumes six (grep over `scripts/`, `src/`, `tests/`, `.github/`).
- Historical documents (`docs/notes/2026-12-10-sp4-remediation-ledger.md`,
  `docs/notes/2026-12-14-sp4-6-reacceptance-signoff.md`) record six partitions
  as history and are left as they are.
- Seal: `ci.yml`, `gate.py` and both test files are task9 selectors, so the
  seal and the CI variable target change. The reseal follows review.

## Lens table

| # | Lens | Status |
|---|---|---|
| 1 | Crash between two durable steps | not applicable: gate scheduling data and CI topology; no durable state |
| 2 | Restore, rollback and migration rewind state | not applicable: no stored state; a rollback is a revert of three files |
| 3 | Old binaries, old data, version fences | holds: old worker receipts carry their own partition count; aggregate rejects a count mismatch (`--partition-count 7` against six workers fails closed) |
| 4 | Every path to the same invariant | fixed here: every weight table and every runner (partitioned CI, local 3B, unpartitioned local) checked in the sweep |
| 5 | Concurrency, shutdown and cutoffs | fixed here: weights measured with four shards running concurrently, as the gate runs them; budget and per-test deadlines unchanged |
| 6 | Authority, identity and scope | not applicable: no identity or authority surface |
| 7 | Fail closed at limits and on the unknown | holds: an unmeasured file keeps the hosted weight, never a lower local one; residual d_m2 floor stated instead of assumed safe |
| 8 | What actually left, and to whom | not applicable: nothing is sent; CI artifacts gain one partition upload |
| 9 | The world outside the daemon | holds, with residual risk: hosted windows-2022 and macOS timings are not measured here (see residual risk) |
| 10 | Evidence and oracles | fixed here: new `test_shard_weights_are_not_below_the_reference_measured_wall_time` failed before the change (16 low weights) and passes after; the workflow contract test failed on `/6` and passes on `/7`; the prediction model was validated against the old layout |
| 11 | The document agrees with itself | fixed here: the closure plan 3B commands and the workflow contract comment name seven partitions; gate.py comments record both calibrations |

## Self-review of the added surface

- The new oracle lists only the 16 raised files. A future lowering of any of
  them below its measurement fails the test. Files within 2 s are not pinned,
  because that is run-to-run noise (3.11 and 3.14 differ by up to 38 s on
  `host_profile`).
- The wheel multiplier is test-driven, not measured.
  - It is the minimal value found by search (1.070 fails, 1.071 passes).
  - It errs toward over-estimating wheel suites.
- The aggregate job now downloads seven artifacts with `continue-on-error`. A
  missing partition is rejected by aggregate validation, as before.

## Verification

- `tests/architecture`: 398 passed, 4 skipped on 3.14 and 3.11.
- `ruff check src tests scripts`: clean.
- `mypy` with `--platform` win32, linux and darwin (684 files): clean.
- lint-imports: 2 kept, 0 broken.
- 3B at the resealed commit follows the Codex review.
