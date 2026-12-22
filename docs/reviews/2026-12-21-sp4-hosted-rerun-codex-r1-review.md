# Verdict — Request changes

Reviewed `b6ef9bf7..f21a3d6f` independently against all 11 review lenses.

**0 P1 · 3 P2 · 0 P3.** The workflow changes look correct. Three evidence-validation defects remain in the reconstruction script.

## Findings

### F1 — P2 — Missing rerun attempts are silently accepted

[Fix note, lines 188–194 and 304–318](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L188)

- **Invariant:** Every expected attempt must contribute to calibration before taking the maximum.
- **Lens:** 6, identity and scope. 10, evidence and oracles.
- **Failure scenario:** Remove the attempt-1 artifact for Windows 3.11 part 3 while retaining attempt 2. The script accepts the remaining directory and can silently discard the slower measurement.
- **Adjacent variants:** Missing attempt 2, duplicated attempts, unexpected artifact IDs, and a flat directory masking multiple attempt directories.

I reproduced acceptance of a single directory per partition for the second hosted run.

**Required correction:** Pin the expected attempt inventory for each hosted partition and verify completeness before calculating maxima.

### F2 — P2 — Shard coverage accepts duplicate measurements

[Fix note, lines 250–296](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L250)

- **Invariant:** Each parallel file must contribute exactly once per worker attempt through a unique shard.
- **Lens:** 4, every path. 10, evidence and oracles.
- **Failure scenario:** Duplicate a valid `pytest-shard-0` step. The dictionary overwrites its previous entry, the file union remains unchanged, and the measurement is counted twice.
- **Adjacent variants:** Duplicate shard indices, overlapping files across shards, unexpected JUnit files and incomplete shard membership.

My in-memory reproduction produced:

| Input | Accepted measurement |
|---|---:|
| Original shard | 2,000 ms |
| Duplicated shard | 4,000 ms |

**Required correction:** Reject duplicate indices and repeated file membership. Validate exact correspondence between the shard commands and their JUnit measurements while retaining support for legitimate variable shard counts.

### F3 — P2 — Backup-mode split exception applies to post-split runs

[Fix note, lines 285 and 319–320](docs/reviews/2026-12-21-sp4-hosted-rerun-fix-note.md#L285)

- **Invariant:** Historical file attribution and timeout fallback must respect the source layout of each measured revision.
- **Lens:** 3, old data. 7, fail closed. 10, evidence and oracles.
- **Failure scenario:** In the second hosted run, a timeout naming only `test_apply_backup_mode.py` also authorizes fallback for `test_apply_backup_mode_part2.py`, despite those files being independently scheduled.
- **Adjacent variants:** A post-split P2 command with no corresponding P2 testcases, independently measured halves, and missing measurements across reruns.

I reproduced both the incorrect timeout propagation and acceptance of a P2 shard containing only original-file testcases.

**Required correction:** Restrict shared timeout attribution and historical split handling to the two pre-split revisions. Require independent coverage for both files afterward.

## Verified successfully

| Review area | Result |
|---|---|
| All 18 uploads set `overwrite: true` | Pass |
| Canonical six-job template | Pass |
| Windows matrix, names, arguments and 11 downloads | Pass |
| Exact artifact-name and destination checks | Pass |
| Ubuntu 2 and macOS 3 partitions preserved | Pass |
| 266 weights retained, 121 increased, none decreased | Pass |
| Both 28-file floor tables match gate weights exactly | Pass |
| 300-second budget and per-test deadlines unchanged | Pass |
| Reference calibration and serial-tail placement contracts | Pass |

The H1 best-effort deletion description agrees with the [upload-artifact implementation](https://raw.githubusercontent.com/actions/upload-artifact/v4.6.2/src/upload/upload-artifact.ts). The worker's independent failure status supports the stated residual-risk argument. Actual rerun behavior remains pending hosted verification.

The prediction table is appropriately identified as predictive. The intermittent Windows and Ubuntu failures and macOS benchmark remain explicitly unresolved.

## Verification boundaries

I directly executed eight focused contract functions successfully and exercised the reconstruction defects with in-memory inputs. The read-only sandbox prevented normal pytest initialization. I did not independently reconstruct the complete four-run dataset or reproduce the prediction table from raw artifacts.

No files were changed. No reseal, 3B, push or CI variable update was performed.

**Hold approval until F1–F3 are closed and the corrected reconstruction reproduces the committed weights.**