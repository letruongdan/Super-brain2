# SP4 review launch redesign: fix note

**Findings:** S2-01 to S2-05 in `2026-12-21-sp4-final-code-codex-review.md`.
**Design:** `../superpowers/specs/2026-12-21-sp4-review-launch-redesign-proposal.md`, approved by the owner on 2026-12-21
after the round-3 hard stop.

`background review launch and accounting / 4. Every path to the same invariant: redesign after round >= 5 (area total: >= 5)`

Any further finding in this area goes to the owner first; no fix is written without a decision.

**Superseded in part:** Codex found R3-01 to R3-04 in this version. The 30-second limit described below no longer exists;
current behaviour is in `2026-12-21-sp4-launch-and-account-simplification-fix-note.md`.

**Adversary:** none. The races are between time, policy changes and the daemon's own threads.

## What changed

- The worker thread asks, the owner thread answers with the one complete gate, and the SQL copy
  (`verify_worker_launch_barrier`, its port method and its adapter) is deleted. `src` is about 90 lines shorter.
- The gate also requires the running lease and a reservation of the current UTC day.
- An exception from the runner is settled as spawned, counted, unknown cost.
- The thread is started before it is published; a failed start settles the job as not run.
- No table, marker, registry or schema change. The pending question is in memory only.

## Findings

All five were reproduced first: 8 of the 16 new tests failed on the old code for these findings, one for each variant.

### S2-01 (P1)

1. **Invariant.** Material leaves only while its exact recipient is authorised at the moment of launch.
2. **Sibling sweep.** Approval expiry, revocation and provider egress: tested through the daemon worker. Quarantine, manual
   and post-session flags, receipt age, active session, quota switched off: tested, they also held before. Synchronous
   execution: always used the complete gate. Restore and stop: refused through the generation, tested in F04.

### S2-02 (P1)

1. **Invariant.** A launch consumes a reservation of the UTC day on which it launches.
2. **Sibling sweep.** Gate: refuses on another day, for the worker and the synchronous path. Reservation before the launch
   (`reserve_provider_invocation_and_quota`) still moves an old reservation to today, which happens before anything is
   sent. Settlement keeps the day, now always the launch day. Midnight inside the milliseconds between the answer and
   `Popen` stays possible and is stated in the design.

### S2-03 (P1)

1. **Invariant.** Once the host may have run, accounting keeps the use and an unknown cost until real usage is known.
2. **Sibling sweep.** The rule sits in `run_prepared_review_subprocess`, which the worker, `execute_review_job_op` and
   `process_service_next_queued_review` share; before, the two synchronous callers let the exception escape without any
   settlement. Reading the output after a run: any failure is now an unreadable output, never "not run". Results that
   the runner itself reports as not spawned are unchanged. A failure inside the runner before the process starts is now
   counted as one use; the design accepts that direction.

### S2-04 (P2)

1. **Invariant.** A thread that never started is never visible to shutdown.
2. **Sibling sweep.** Stop between preparation and start: existing path, same settlement helper. Threads inside the
   bounded process runner: a failure there is an exception from the runner, covered by S2-03.

### S2-05 (P2, now confirmed)

1. **Invariant.** Only the holder of the running lease may cause the external effect.
2. **Sibling sweep.** It is reachable: `JobService.cancel` can cancel a running job, and the old code sent the material
   anyway. Reservation and gate now share `is_running_lease`; the terminal transaction already compared the lease. After
   such a cancel the reservation stays counted until reconciliation, as before.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | holds | The launch question is not durable. A crash after the answer leaves the same reserved row as before, which start-up reconciliation handles. |
| 2. Restore, rollback, migration | holds | A restore changes the generation, wakes the worker and refuses the launch. No schema change. |
| 3. Version fences | not applicable | No stored format, wire format or schema changed. |
| 4. Every path to the invariant | fixed here | One gate for the worker and the synchronous path; the second implementation is gone. |
| 5. Concurrency and shutdown | fixed here | Stop and restore wake the waiting worker, so the owner can join it. The 30 s limit was wrong about late answers (R3-01) and is removed. |
| 6. Authority, identity, scope | fixed here | Recipient approval, egress lineage and the running lease are checked at launch. |
| 7. Fail closed | fixed here | Other day, missing reservation, failed check or no answer all refuse. |
| 8. What left, and to whom | fixed here | Nothing is passed to the runner before the answer; what may have left is counted. |
| 9. World outside the daemon | holds | Executable and containment checks in the runner are unchanged; the gate still runs again directly before `Popen`. |
| 10. Evidence and oracles | fixed here | New tests drive the real `DaemonReviewWorker` with real stores. Eight broken variants are caught; the ninth (no separate receipt check) is equivalent, because the send check verifies the receipt too. |
| 11. Documents agree | fixed here | Stream B's note describes the deleted barrier; this note supersedes that part. The ledger is updated at sign-off. |

## Verification

- New file `tests/integration/test_sp4_review_launch_owner_gate.py`: 16 passed on 3.11 and 3.14 (6.9 s).
- 3.14: Stream A, B, D and M2 rehearsal 44; admission and commit/restore 49; review input, native probe and storage 1060
  passed, 37 skipped; daemon, retry and shutdown 45; host profile 147; architecture 412 passed, 4 skipped.
- 3.11: admission and commit/restore 49; Stream A, D and M2 37; Stream B, input and new tests 46.
- In the first host-profile run two bytecode tests failed because the shell had `PYTHONDONTWRITEBYTECODE=1`; both passed
  with it unset.
- `ruff`, `mypy --strict` on `src` and the new test, and `lint-imports` are clean.
- The new file is registered in the reference table (6 900 ms, 16 cases) and in the shard weights with the existing rule
  for files without a hosted run (1.35 x local = 9 400 ms).
- Pending: independent review, reseal, local 3B, hosted run.
