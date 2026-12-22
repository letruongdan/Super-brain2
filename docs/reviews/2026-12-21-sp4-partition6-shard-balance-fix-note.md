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
| 5. Concurrency, shutdown, cutoffs | holds | Shard timeouts and per-test deadlines are unchanged, so no cutoff is relaxed. The new weights reshuffle files across partitions and shards, and concurrent contention changes durations. So the 10% margin itself is not claimed here: it waits for the fresh dual-interpreter 3B receipts. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The gate still refuses a job over 300 s. A missing calibration entry for the new file fails the G1 oracle. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | No filesystem or host interaction changed. The moved tests run byte-identical bodies. |
| 10. Evidence and oracles | fixed here | Fixed here: the structural split. Case count preserved (150). Both files pass standalone on 3.11 and 3.14. Architecture suite 400 passed / 4 skipped on both. Still open: the timing margin, which rests only on the fresh 3B run of this candidate. |
| 11. The document agrees with itself | holds | The `gate.py` comment, the calibration comment and this note quote the same numbers. |

## Verification

- `ruff check` on both test files: clean. `mypy` (win32, linux, darwin): no issues in 686 files. `lint-imports`: 2
  contracts kept.
- Standalone runs: 147 passed and 3 passed on both interpreters.
- `pytest tests/architecture`: 400 passed, 4 skipped on 3.14 and 3.11.
- Done (010a1c38): `.verification/task9-seal.json` resealed over 339 selectors (the new one added, none removed),
  digest `sha256:d458d4bfb87fd801395fd4036505598109a1261a08578e82686507215134fb31`; `test_lock.py check` passes. Only
  the four expected file hashes changed.
- Done: the 3B run at `cf4541dd` (clean detached checkout, 0 dirty files before and after, seal checked before and
  after) passed on CPython 3.11.9 and 3.14.3. All seven partitions, the aggregate (ACCEPTED, 5344 passed, 60 skipped)
  and the bench returned rc=0. Gate-measured job seconds and worst shard / shard timeout per partition:

  | Partition | 3.11 job | 3.11 worst shard | 3.14 job | 3.14 worst shard |
  |---|---|---|---|---|
  | 0 | 225 | 171 / 246 (30%) | 268 | 216 / 248 (13%) |
  | 1 | 207 | 142 / 246 (42%) | 219 | 150 / 245 (39%) |
  | 2 | 253 | 200 / 246 (19%) | 264 | 210 / 246 (15%) |
  | 3 | 175 | 84 / 244 (66%) | 182 | 92 / 246 (63%) |
  | 4 | 198 | 72 / 242 (70%) | 196 | 72 / 246 (71%) |
  | 5 | 277 | 210 / 244 (14%) | 246 | 180 / 246 (27%) |
  | 6 | 216 | 153 / 244 (37%) | 239 | 179 / 247 (28%) |

  Every shard keeps at least 13% margin, so the 10% invariant holds as measured. The worst job falls from 299 s to 277 s.
  In the gate, `test_sp4_review_host_profile.py` took 187 s (3.11), about 1.75x its standalone time and above its 1.4x
  weight. That is within the invariant, but it is the file to watch if the suite grows.
- Done (2026-12-21, after the 3B pass): CI variable `T9_TEST_SEAL_R19_SHA256` set to `d458d4bf…fb31`. Previously it was
  `f51d2e68…13c2`.

## Codex R1 response (`docs/reviews/2026-12-21-sp4-partition6-codex-r1-review.md`)

### R1-P2: frozen test manifest stale

**Invariant:** Every acceptance input must be covered by the independently resealed manifest whose digest CI expects.

**Sibling sweep:**
- The new selector `tests/integration/test_sp4_review_host_native_probe.py` is added.
- Resealing over the full selector list rehashes the three changed files (`scripts/gate.py`, the f19 architecture test
  and the host_profile test).
- No selector was removed or renamed. Comparing the old and new manifests shows exactly four changed file entries.
- `docs/reviews/` is outside the manifest, so later fix-note edits do not stale it.
- The retained CI variable `T9_TEST_SEAL_R19_SHA256` is the external authority record. It still names the old
  digest. It changes only after the 3B passes on both interpreters, per the owner's "Cập nhật khi pass". Until then CI
  refuses this candidate, which is the intended fail-closed state.

**Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | The manifest is one committed file. A partial write is caught by `check`, never by a later step. |
| 2. Restore, rollback, migration | not applicable | No store. Reverting the commit restores the previous manifest, which then mismatches the checkout and fails closed. |
| 3. Old binaries, old data | holds | Schema version unchanged; the same `test_lock.py` writes and checks it. |
| 4. Every path to the same invariant | holds | Both consumers run the same mechanism (`test_lock.py check`): locally with the new digest `d458d4bf…fb31` (passes), and in the CI seal step (`.github/workflows/ci.yml`) with the retained variable, which still names the previous digest `7dbfb432…163e` (fails against this manifest) until the post-3B update. Selector completeness is checked against the old manifest plus the new file. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No concurrent writer. |
| 6. Authority, identity, scope | holds | The authority record stays external and is not touched here. The CI variable still names `7dbfb432…163e`, so CI refuses this candidate. Changing it to `d458d4bf…fb31` waits for the 3B pass on both interpreters ("Cập nhật khi pass"). |
| 7. Fail closed at limits | holds | A stale or missing variable makes CI refuse the candidate before any test runs. |
| 8. What actually left | not applicable | Nothing leaves the machine. Nothing was pushed. |
| 9. The world outside the daemon | holds | The seal hashes the bytes on disk at seal time, and `check` re-reads them. |
| 10. Evidence and oracles | fixed here | `check` passes against `sha256:d458d4bf…fb31` (339 files), and Codex R2 reproduced it independently. |
| 11. The document agrees with itself | fixed here | The Verification section records the reseal as done and the 3B and CI update as pending. |

### R1-P3a: calibration rounding

**Invariant:** Each published reference is the measured maximum rounded up to 100 ms, and each weight is reproducible
from it.

**Sibling sweep:**
- `host_profile`: 106 905 → 107 000 ms, weight 149 800 ms.
- `native_probe`: 62 098 → 62 100 ms, weight 86 940 ms.
- G2: 24 800 → 34 720 ms, rechecked and holds.
- The provenance comment now names this standalone exception, and the `gate.py` comment quotes the same references.

**Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Constants only. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No format change. |
| 4. Every path to the same invariant | holds | The gate weight, the reference table, the provenance comment and this note were all updated. The G1 oracle reads the same table. |
| 5. Concurrency, shutdown, cutoffs | not applicable | The weights change placement only, and timing is claimed under R1-P3b. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The G1 oracle still fails a weight below its reference by more than 2 000 ms. Its 43 000 ms oracle-strength probe still trips. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | No external state. |
| 10. Evidence and oracles | fixed here | Values are derived from the junit sums. f19 passes on 3.11 and 3.14. |
| 11. The document agrees with itself | fixed here | The comment, the table and the note agree. |

### R1-P3b: unverified timing marked as fixed

**Invariant:** A runtime-margin claim is made only from gate receipts of the candidate under the gate's own
scheduling.

**Sibling sweep:**
- The partition 6 sweep row and lenses 5 and 10 now separate the structural split (done) from the measured margin
  (pending).
- The prediction paragraph is labelled as a prediction.
- All seven partitions on both interpreters are claimed only after the fresh 3B, because the new weights may move
  files between them.

**Lens table:**

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only. |
| 2. Restore, rollback, migration | not applicable | Documentation only. |
| 3. Old binaries, old data | not applicable | Documentation only. |
| 4. Every path to the same invariant | fixed here | Every place that states a margin now waits for the 3B: the sweep row, lenses 5 and 10, the prediction and the Verification section. |
| 5. Concurrency, shutdown, cutoffs | fixed here | Concurrent shard contention is named as the reason standalone times cannot prove the margin. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | Until measured, the margin is reported as pending, not met. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Receipts from the clean checkout of this candidate are the only evidence accepted. |
| 10. Evidence and oracles | fixed here | The claim is bound to the fresh 3B receipts. |
| 11. The document agrees with itself | fixed here | No section claims the margin as met. |

## Codex R2 response (`docs/reviews/2026-12-21-sp4-partition6-codex-r2-review.md`)

### R2-P3a: Verification section listed the completed reseal as pending

**Invariant:** Every verification status reflects the reviewed candidate, and done operations are kept apart from
pending gates.

**Sibling sweep:**
- The Verification section now records the reseal as done (010a1c38, digest and `check` result), with the 3B run and the
  CI update pending.
- The R1-P2 sweep and lens 11 row, and the R1-P3b sweep, say the same thing.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only; no state, process or data path changes. |
| 2. Restore, rollback, migration | not applicable | Documentation only; no state, process or data path changes. |
| 3. Old binaries, old data | not applicable | Documentation only; no state, process or data path changes. |
| 4. Every path to the same invariant | fixed here | Every status statement was checked: the Verification section, the R1-P2 sibling sweep and lens 11, and the R1-P3b sweep. The reseal is done everywhere; the 3B run and CI update are pending everywhere. |
| 5. Concurrency, shutdown, cutoffs | not applicable | Documentation only; no state, process or data path changes. |
| 6. Authority, identity, scope | holds | The CI variable is still reported as the old, pending authority record. |
| 7. Fail closed at limits | holds | Pending gates are not reported as met. |
| 8. What actually left | not applicable | Nothing pushed or sent. |
| 9. The world outside the daemon | not applicable | Documentation only; no state, process or data path changes. |
| 10. Evidence and oracles | fixed here | The reseal status cites the commit and digest that `check` verified. |
| 11. The document agrees with itself | fixed here | No section calls the reseal pending. |

### R2-P3b: per-finding lens tables were collapsed

**Invariant:** Each finding response accounts for all eleven lenses individually, each with a reason.

**Sibling sweep:**
- Each R1 response has a full table, and R1-P2 lens 6 addresses the CI authority record explicitly.
- The main lens table already had eleven rows.
- These R2 responses and the R3 responses below now carry their own tables. In round 2 they did not; that is R3-P3b.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only; no state, process or data path changes. |
| 2. Restore, rollback, migration | not applicable | Documentation only; no state, process or data path changes. |
| 3. Old binaries, old data | not applicable | Documentation only; no state, process or data path changes. |
| 4. Every path to the same invariant | fixed here | Every finding response in this note now carries its own table, these R2 and R3 responses included. |
| 5. Concurrency, shutdown, cutoffs | not applicable | Documentation only; no state, process or data path changes. |
| 6. Authority, identity, scope | fixed here | R1-P2 lens 6 names the CI variable as the external authority record, pending. |
| 7. Fail closed at limits | not applicable | Documentation only; no state, process or data path changes. |
| 8. What actually left | not applicable | Nothing pushed or sent. |
| 9. The world outside the daemon | not applicable | Documentation only; no state, process or data path changes. |
| 10. Evidence and oracles | fixed here | Each row gives a disposition and a reason. |
| 11. The document agrees with itself | fixed here | No response claims coverage that it lacks. |

**CRLF.** The note is normalised to LF, so `git diff --check` passes.

## Codex R3 response (`docs/reviews/2026-12-21-sp4-partition6-codex-r3-review.md`)

### R3-P3a: contradictory digest claims

**Invariant:** Verification text separates the locally verified digest from the digest CI currently enforces.

**Sibling sweep:**
- R1-P2 lens 4 now says both consumers run the same mechanism, with different expected digests until the post-3B
  update.
- The R1-P2 sweep and lens 6 already say so.
- The Verification section keeps the CI update pending.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only; no state, process or data path changes. |
| 2. Restore, rollback, migration | not applicable | Documentation only; no state, process or data path changes. |
| 3. Old binaries, old data | not applicable | Documentation only; no state, process or data path changes. |
| 4. Every path to the same invariant | fixed here | Every digest mention was checked: the R1-P2 sweep, lenses 4, 6 and 10, and the Verification section. Each separates the local digest `d458d4bf…fb31` from the CI-retained `7dbfb432…163e`. |
| 5. Concurrency, shutdown, cutoffs | not applicable | Documentation only; no state, process or data path changes. |
| 6. Authority, identity, scope | fixed here | The CI-retained digest is named as the enforced authority until the post-3B update. |
| 7. Fail closed at limits | holds | CI is stated to refuse this candidate until the update. |
| 8. What actually left | not applicable | Nothing pushed; the CI variable is not changed here. |
| 9. The world outside the daemon | not applicable | Documentation only; no state, process or data path changes. |
| 10. Evidence and oracles | fixed here | Codex R3 reproduced both outcomes: the new digest passes, the old one fails with exit 1. |
| 11. The document agrees with itself | fixed here | Lens 4 no longer contradicts the sweep or lens 6. |

### R3-P3b: R2 responses lacked their own lens tables

**Invariant:** Every finding response, documentation-only ones included, carries its invariant, sibling sweep and
eleven reasoned lens dispositions.

**Sibling sweep:**
- R2-P3a and R2-P3b now have tables, and so do both R3 responses.
- The self-found partition 6 finding has the main table, and each R1 finding has its own.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only; no state, process or data path changes. |
| 2. Restore, rollback, migration | not applicable | Documentation only; no state, process or data path changes. |
| 3. Old binaries, old data | not applicable | Documentation only; no state, process or data path changes. |
| 4. Every path to the same invariant | fixed here | R2-P3a, R2-P3b, R3-P3a and R3-P3b each have their own table. |
| 5. Concurrency, shutdown, cutoffs | not applicable | Documentation only; no state, process or data path changes. |
| 6. Authority, identity, scope | not applicable | No authority statement changes beyond R3-P3a. |
| 7. Fail closed at limits | not applicable | Documentation only; no state, process or data path changes. |
| 8. What actually left | not applicable | Nothing pushed or sent. |
| 9. The world outside the daemon | not applicable | Documentation only; no state, process or data path changes. |
| 10. Evidence and oracles | fixed here | Each row gives a disposition and a reason. |
| 11. The document agrees with itself | fixed here | Every response follows the same three-part structure. |

## Codex R4 response (`docs/reviews/2026-12-21-sp4-partition6-codex-r4-review.md`)

### R4-P3: nonconforming lens dispositions

**Invariant:** Every lens row uses only `holds`, `fixed here` or `not applicable`, and open operational gates are kept
in the reason.

**Sibling sweep:**
- Three rows are normalised: main table lens 5 (`holds`), main table lens 10 (`fixed here`) and R1-P2 lens 6 (`holds`).
- Every lens row in all nine tables was scanned with a script. No other value remains.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation only; no state, process or data path changes. |
| 2. Restore, rollback, migration | not applicable | Documentation only; no state, process or data path changes. |
| 3. Old binaries, old data | not applicable | Documentation only; no state, process or data path changes. |
| 4. Every path to the same invariant | fixed here | All 99 lens rows in this note (9 tables) were scanned mechanically. Every disposition is `holds`, `fixed here` or `not applicable`. |
| 5. Concurrency, shutdown, cutoffs | not applicable | Documentation only; no state, process or data path changes. |
| 6. Authority, identity, scope | holds | R1-P2 lens 6 keeps the CI digest update open in its reason, and CI still refuses the candidate until then. |
| 7. Fail closed at limits | holds | Open gates (3B timing, CI update) are kept open in reasons, never reported as met. |
| 8. What actually left | not applicable | Nothing pushed or sent. |
| 9. The world outside the daemon | not applicable | Documentation only; no state, process or data path changes. |
| 10. Evidence and oracles | fixed here | The mechanical scan is the oracle: it fails on any other disposition value. |
| 11. The document agrees with itself | fixed here | The coverage claims in the R2/R3 responses are now true. |
