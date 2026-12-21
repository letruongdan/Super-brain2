# SP4 partition 6 shard balance — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, base `392f6c23`. Owner instruction: "Cân bằng lại partition 6 trước".

## Finding (self-found in the 3B run at 392f6c23)

The 3B gate run passed on both interpreters, but Windows partition 6 on CPython 3.11 used 299 of its 300 s job budget.
Its pytest shard 1 ran 244.2 s against a 245.6 s shard timeout, and that shard held one file only:
`tests/integration/test_sp4_review_host_profile.py` (237 s of test time in the gate, 211 s on 3.14). The gate schedules
whole files, so no partition or shard placement can make that shard shorter than the file itself.

## Invariant

Every pytest shard of the gate must finish with at least 10% margin to its shard timeout, measured in the gate, which
requires that no single scheduled test file needs more than that on its own.

## Fix

- The three slowest tests of the file (the native-probe output verdicts: 75.6 s, 24.1 s and 14.6 s of the 237 s on 3.11)
  moved verbatim to `tests/integration/test_sp4_review_host_native_probe.py`. That file imports the four helpers they
  use (`_BUILD_DIGEST`, `_MODEL_DIGEST`, `_OPENROUTER_PROVIDER_DIGEST`, `_real_fake_exe`) from the original module, the
  pattern `test_apply_backup_mode.py` already uses. It keeps the original import order: `tests.support.pyc_ready` first,
  then `review_profile` before `probe_o9_hosts`.
- `scripts/gate.py`: `test_sp4_review_host_profile.py` 226 400 → 149 800 ms, new
  `test_sp4_review_host_native_probe.py` 86 940 ms; each exactly 1.4x its standalone max (JUnit sum, max of both
  interpreters rounded up to 100 ms), the G2 convention.
- `tests/architecture/test_sp4_remed_e_gate_f19.py` reference calibration: `(107000, 147, 0, 0)` and `(62100, 3, 0, 0)`,
  with the provenance comment extended to name this standalone exception.

Standalone measurements (wall-clock / junit sum):

| File | 3.11 | 3.14 |
|---|---|---|
| `test_sp4_review_host_profile.py` (147 cases) | 108 s / 106 905 ms | 89 s / 85 873 ms |
| `test_sp4_review_host_native_probe.py` (3 cases) | 67 s / 62 098 ms | 43 s / 39 549 ms |

The 150 cases are unchanged in total: 147 + 3 = the 150 junit cases of the 392f6c23 run.

## Sibling sweep

Worst pytest shard of every partition in the 392f6c23 3B run (s = seconds, cap = shard timeout):

| Partition | 3.11 worst / cap | 3.14 worst / cap | File dominating that shard | Margin ≥ 10% |
|---|---|---|---|---|
| 0 | 194 / 245 | 218 / 249 | `test_sp4_remed_d_m2.py` (190 / 211 s) | holds (21% / 12%) |
| 1 | 127 / 244 | 144 / 245 | `test_kernel_crash_recovery.py` | holds |
| 2 | 207 / 245 | 209 / 239 | `test_apply_backup_mode.py` (202 / 205 s) | holds (16% / 13%) |
| 3 | 82 / 245 | 89 / 246 | `test_apply_journal_crash_matrix.py` | holds |
| 4 | 72 / 243 | 69 / 245 | `test_kernel_send_attempts.py` / `test_capture_ack_and_crash_matrix.py` | holds |
| 5 | 138 / 245 | 154 / 246 | `test_sp3_skill_restore.py` | holds |
| 6 | **244 / 246** | 218 / 246 | `test_sp4_review_host_profile.py` | **violated** (1% / 11%); structural split fixed here, measured margin pending the post-reseal 3B |

- The serial phase (at most 39 s against a 162 s cap) holds.
- Other places relying on the shard estimates:
  - The G1 calibration oracle (`test_shard_cost_estimates_cover_the_reference_measurements`) now requires both new
    entries. Its oracle-strength check that lowers `host_profile` to 43 000 ms still fails below the new 107 000
    reference.
  - The `cpu_count` invariance test still uses the `host_profile` path only as a name.
  - Nothing else in the repository names the moved tests by node id. Historical notes name them by function only, and
    those names are unchanged.

There is no automated per-file ceiling, because the estimate table mixes hosted and local measurements. For example,
`test_apply_backup_mode.py` is estimated at 240 000 ms but ran 205 s here. A uniform ceiling would need the whole table
recalibrated first. The invariant is checked on gate-measured shard times, the evidence this note relies on.

Prediction only, not evidence (it uses standalone times for the two split files, while the gate reshuffles
other files and runs shards concurrently): from the 392f6c23 junit per-file times with the split applied: partition 6 drops to about 219 s (3.11) and
235 s (3.14). The worst predicted job is partition 0 on 3.14, at about 279 s, unchanged in cause (`test_sp4_remed_d_m2.py`).

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test-file move and scheduling weights; no durable state. |
| 2. Restore, rollback, migration | not applicable | No store touched. |
| 3. Old binaries, old data | not applicable | No payload or schema change. |
| 4. Every path to the same invariant | holds | Every partition and shard on both interpreters is checked in the sweep above, and the serial phase too. |
| 5. Concurrency, shutdown, cutoffs | pending | Shard timeouts and per-test deadlines are unchanged. New weights reshuffle files across partitions and shards, and concurrent contention changes durations, so the margin is claimed only from the fresh 3B receipts. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The gate still refuses a job over 300 s. A missing calibration entry for the new file fails the G1 oracle. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | No filesystem or host interaction changed. The moved tests run byte-identical bodies. |
| 10. Evidence and oracles | fixed here (structure), pending (timing) | Case count preserved (150). Both files pass standalone on 3.11 and 3.14. Architecture suite 400 passed / 4 skipped on both. The budget claim rests only on a fresh 3B run after reseal. |
| 11. The document agrees with itself | holds | The `gate.py` comment, the calibration comment and this note quote the same numbers. |

## Verification

- `ruff check` on both test files: clean. `mypy` (win32, linux, darwin): no issues in 686 files. `lint-imports`: 2
  contracts kept.
- Standalone runs: 147 passed and 3 passed on both interpreters.
- `pytest tests/architecture`: 400 passed, 4 skipped on 3.14 and 3.11.
- Pending: reseal `.verification/task9-seal.json` with the new selector and rerun 3B on 3.11 and 3.14.

## Codex R1 response (`docs/reviews/2026-12-21-sp4-partition6-codex-r1-review.md`)

### R1-P2: frozen test manifest stale

- **Invariant:** Every acceptance input must be covered by the independently resealed manifest whose digest CI expects.
- **Sibling sweep:**
  - The new selector `tests/integration/test_sp4_review_host_native_probe.py` is added.
  - The three changed files (`scripts/gate.py`, the f19 architecture test, the host_profile test) are rehashed by
    resealing over the full selector list.
  - No selector was removed or renamed.
  - The retained CI variable `T9_TEST_SEAL_R19_SHA256` changes only after the 3B passes on both interpreters, per the
    owner's earlier "Cập nhật khi pass".
- **Lens table:**
  - Fail closed (7): fixed here. The reseal is a separate commit, and CI refuses a mismatch until the variable is
    synchronized.
  - Evidence (10): fixed here. `test_lock.py check` is run against the new digest.
  - Every other lens: not applicable, because only manifest bytes change.

### R1-P3a: calibration rounding

- **Invariant:** Each published reference is the measured maximum rounded up to 100 ms, and each weight is reproducible
  from it.
- **Sibling sweep:**
  - `host_profile` changes to 107 000 ms / 149 800 ms. `native_probe` stays at 62 100 ms / 86 940 ms, since
    62 098 rounds up to 62 100.
  - G2 (24 800 ms / 34 720 ms) was rechecked and holds.
  - The provenance comment now names this standalone exception.
- **Lens table:**
  - Evidence (10) and Document (11): fixed here.
  - Every other lens: not applicable, because only constants and comments change.

### R1-P3b: unverified timing marked as fixed

- **Invariant:** A runtime-margin claim is made only from gate receipts of the candidate under the gate's own
  scheduling.
- **Sibling sweep:**
  - The sweep row for partition 6 and lenses 5 and 10 now separate the structural split (done) from the measured
    margin (pending).
  - The prediction paragraph is labelled as a prediction.
  - The other six partitions are likewise claimed only after the fresh 3B, because the new weights may move files
    between them.
- **Lens table:**
  - Evidence (10), Concurrency (5) and Document (11): fixed here.
  - Every other lens: not applicable, because this is a documentation-only change.
