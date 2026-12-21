# SP4 hosted gate budget on all three platforms — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, PR #4. Owner decisions:
- Split `test_apply_backup_mode.py` and move Windows to nine partitions ("Ok").
- Partition Ubuntu into two workers plus an aggregate, and macOS into three ("Ok").

## Finding (hosted run [50712261905](https://github.com/letruongdan/Super-brain2/actions/runs/50712261905) at `3f7e41e0`)

Several jobs spent the 300 s budget. The worst cell per platform:
- **windows-2022:** partition 1 on 3.11, and partition 2 on both interpreters. The shard holding
  `test_apply_backup_mode.py` timed out at its roughly 248 s shard timeout, because that file alone exceeded a hosted
  shard.
- **ubuntu-latest:** the single unpartitioned job, on both interpreters.
- **macos-latest:** part 1/2 on 3.11.

The local 3B had passed with every job within budget. Hosted runners are slower for most files, but not uniformly.

## Invariant

Every hosted and local gate job must fit its 300 s budget. That requires that no single scheduled file exceeds a
shard's timeout, and that the cell count per platform gives each partition room on the slowest environment it runs on.

## Fix

1. **Split `test_apply_backup_mode.py`.** Its 78 test functions go into two time-balanced halves (109 s each, by the
   local in-gate max): 35 stay, 43 move verbatim to `test_apply_backup_mode_part2.py`.
   - The new file imports the 24 module-level helpers it needs from the original, plus the `e2e` fixture from the
     copied header.
   - All 99 definitions are byte-identical; there are 288 cases in total (119 + 169).
   - The Windows M1 portability suite list and `test_t9_ci_seal.py` name the new file.
2. **Windows: nine partitions** (`ci.yml` worker matrix, worker and aggregate `--partition` and `--partition-count`,
   and two more aggregate downloads). `test_gate_receipt.py` pins this with the owner decision.
3. **Ubuntu: two partitioned workers plus an aggregate.** These are `gate-ubuntu-worker` and `gate-ubuntu-aggregate`,
   mirroring the macOS jobs and replacing the single `gate` job. **macOS: three partitions.** The CI contract tests
   (`test_gate_receipt.py`, `test_t9_ci_seal.py`, `test_t9_ci_checkout_bytes.py`) now check the same worker/aggregate
   contract on all three platforms.
   - `main` has no branch protection or rulesets, so renamed checks break no required check.
4. **Hosted-calibrated weights.** Every parallel weight in `_HEAVY_FILE_COST_MS` is the maximum of:
   - its `REFERENCE_CALIBRATION` entry;
   - its hosted windows-2022 in-gate JUnit time in run 50712261905, or the local in-gate time x 1.35 where its shard
     timed out and wrote no JUnit;
   - its local in-gate JUnit time at cf4541dd;

   rounded up to 100 ms. Serial weights are unchanged. The SW9-7 placement oracle now pins the four weights it was
   derived from, so it tests the algorithm rather than the calibration.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Scheduling, weights and CI layout; no durable state. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No payload or schema change. Aggregation verifies the partition count each worker receipt declares, so a 7-partition receipt cannot pass a 9-partition aggregate. |
| 4. Every path to the same invariant | fixed here | Every hosted gate path was swept: Windows workers 0–8 and their aggregate, the Ubuntu workers 0–1 and their aggregate (new), and the macOS workers 0–2 and their aggregate. The Windows M1 portability job runs a suite list, not a timed gate, and it gains the new part2 file. The local 3B runs the Windows nine-partition layout. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The 300 s job budget and the per-test deadlines are unchanged. Only the placement of whole files and the number of cells change. The worst single file on Windows (`test_sp4_remed_d_m2.py`, 207 s hosted) stays below a shard timeout of about 248 s, with no further split. |
| 6. Authority, identity, scope | not applicable | No authority path. The seal and CI variable are handled separately: reseal, then the CI variable update after the 3B pass. |
| 7. Fail closed at limits | holds | The gate still refuses any job over 300 s. Under the G1 oracle every weight stays at or above its local reference; the new weights are maxima. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Hosted runner speed varies per file (host_profile: 63 s hosted vs 187 s local in-gate). The weights take the maximum of both environments, so neither one is under-weighted. |
| 10. Evidence and oracles | fixed here | Predictions use the hosted JUnit of run 50712261905 and the local JUnit of the 3B run at cf4541dd. Windows, nine partitions: hosted worst about 279 / 272 s and local worst about 255 / 281 s (3.11 / 3.14). macOS, three partitions: about 233 / 205 s. Ubuntu, two partitions: about 263 / 270 s. All of these are predictions; the claim rests only on the fresh 3B receipts and the next hosted run. |
| 11. The document agrees with itself | fixed here | The `gate.py` comment states the recalibration rule. The f19 comment says the weights are not derived from its table alone. The CI contract tests name the owner decision of 2026-12-21. |

## Verification

- `pytest tests/architecture`: 403 passed, 4 skipped on Windows 3.14 and on 3.11.
- WSL Linux, on the changed test files plus the gate/CI architecture tests: 507 passed, 171 skipped on 3.14 and on
  3.11.
- Both `apply_backup_mode` files standalone on Windows:
  - 3.11: 119 passed, and 167 passed + 2 skipped.
  - 3.14: the same counts.
- `ruff check` clean. `mypy` clean on win32, linux and darwin (687 files). `lint-imports`: 2 contracts kept.
- CI layout mutations: macOS back to two partitions, and Ubuntu missing its part-1 download. The contract test fails on
  each.
- Pending:
  - reseal;
  - local 3B with nine Windows partitions on 3.11 and 3.14;
  - push;
  - after the 3B pass, the `T9_TEST_SEAL_R19_SHA256` update;
  - the next hosted run, which decides the timing claim on all three platforms.
