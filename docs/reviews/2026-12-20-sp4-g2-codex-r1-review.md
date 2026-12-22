# Independent review — SP4 G2

**HEAD** `c8fa90aa` · **Parent** `b5338901` · **Branch** `sp4_review_promotion`

I found **2 P1, 1 P2 and 1 P3**. The distinction between readiness and cleanup is sound. Two retry paths still violate the intended invariant.

## Findings

### F1 — P1 · Real-host retries can repeat a model invocation

**Location** `scripts/probe_o9_hosts.py:540–547, 2006–2015, 2333–2342`
**Lenses** 5 — Concurrency and cutoffs, 8 — What actually left, 9 — External behavior.

**Invariant:** A retry must not repeat an externally observable action without establishing that the preceding attempt could not have performed it.

`_process_tree.py:412–445` distinguishes `process_resumed` from `process_fully_resumed`. The Windows implementation calls `ResumeThread` at `_o9_win32_job.py:170` before completing thread enumeration and checking the remaining deadline.

A concrete sequence:

1. The primary thread resumes and starts executing.
2. The controller is descheduled while the CLI continues running.
3. The deadline expires before the controller completes its resume checks.
4. The result reports `process_resumed=True`, `process_fully_resumed=False`, successful cleanup and timeout.
5. `_deadline_target_not_ready` authorizes another invocation.

Both real-host paths supply the actual positive prompt and configured provider credentials. A 0.25-second timeout provides no guarantee that a request cannot leave the machine. Cleanup cannot retract a dispatched request.

I confirmed using the committed classifier in an isolated, in-memory check that this partially resumed result returns `True`.

**Required change:** Restrict real-host retries to proven pre-execution outcomes. Treat any resumed thread as potentially having performed external work. If zero model calls is a hard requirement, enforce that independently of elapsed time.

**Adjacent variants:** Resume followed by controller suspension, partial thread enumeration, fast provider dispatch, staged Codex credentials, Claude settings, and reused isolated homes.

### F2 — P1 · Fixture retries can accept identities from an earlier attempt

**Location** `scripts/probe_o9_hosts.py:392–425, 540–547, 835–850`
**Lenses** 4 — Every path, 6 — Identity and scope, 7 — Fail closed, 10 — Evidence.

**Invariant:** A successful cleanup verdict must use identities belonging to the exact process tree exercised by the conclusive attempt.

The fix note asserts that a written `hang_tree_pids.json` prevents retry. The implementation does not establish that.

Two paths permit stale evidence:

- An attempt writes valid identities but reports incomplete resume. The classifier still retries, even with `identities_ready=True`.
- The identity file exists, but a transient pinned-read failure returns `(), None`. The classifier treats this identically to an absent file.

The subsequent attempt uses the same pathname. If it resumes fully but times out before replacing the file, the previous identities can be read successfully.

`_evaluate_deadline_cleanup` combines observed and recorded identities and verifies that they exited. It does not establish that the recorded parent belongs to the current attempt.

I confirmed in an isolated check that the classifier permits retry with recorded identities and that the evaluator accepts unrelated, already-exited identities when exit observation succeeds.

This can produce a false `VERIFIED` receipt.

**Required change:** Isolate identity evidence per attempt or bind it to an independently captured current-attempt identity. Distinguish absence from unreadable or invalid evidence.

**Adjacent variants:** Existing valid JSON, malformed JSON, transient sharing violations, incomplete resume after publication, stale temporary files, and PID reuse with different creation times.

### F3 — P2 · The new loaded-host regression test remains timing-dependent

**Location** `tests/integration/test_sp4_g2_deadline_readiness.py:127–145`
**Lenses** 5 — Cutoffs, 10 — Evidence and oracles.

**Invariant:** A regression oracle must accept every valid execution of the specified retry policy.

The test reduces the first actual deadline to 10 ms and then requires exactly:

```python
assert requested == [1.0, 5.0]
```

On a sufficiently loaded host, the second attempt can legitimately exceed five seconds. The third attempt can then succeed, producing a correct `VERIFIED` receipt while the test fails.

The first attempt may also expire before `Popen`, allowing the test to pass without exercising the original missing-identities failure.

**Required change:** Deterministically inject the intended first-attempt outcome, retain real final cleanup verification, and cover successful recovery on the third attempt separately.

**Adjacent variants:** Pre-spawn expiry, pre-resume expiry, missing identities after full resume, third-attempt recovery and exhaustion on both Python versions.

### F4 — P3 · Calibration provenance overstates the new weight and miscounts tests

**Location** `scripts/gate.py:354, 413`; `tests/architecture/test_sp4_remed_e_gate_f19.py:336–337, 496`
**Lenses** 10 — Evidence, 11 — Document consistency.

**Invariant:** Calibration metadata must accurately represent its measurements, case counts and stated adjustment.

| Item | Recorded | Verified |
|---|---:|---:|
| Standalone maximum | 13,100 ms | Reported measurement |
| Claimed multiplier | 1.4× | 1.374× |
| Corresponding 1.4× weight | 18,000 ms | 18,340 ms |
| New test functions | 4 | 5 |

The new file contains five test functions. The reference entry records four parallel cases and zero serial cases.

The weight discrepancy is small and within the existing 2-second tolerance. It does not independently establish a budget failure.

**Required change:** Correct the collected case count and either record the actual rounded multiplier or use a weight consistent with the stated factor.

**Adjacent variants:** Collection counts after `split_serial`, rounding conventions, newly introduced files and calibration after the additional regression tests.

## Other review results

| Area | Assessment |
|---|---|
| `deadline_before_spawn` | Correctly separated from genuine `Popen` failure. |
| Legacy wrapper | Correctly returns `rc=None` and fails closed. |
| Review runner | Correctly reports the new outcome as `spawned=False`. |
| Cleanup failure | Genuine failed cleanup and incomplete job drain prevent ordinary retries. |
| Surviving processes | No new direct survivor-leak path identified in the production cleanup implementation. |
| Retry bounds | Three attempts are enforced. Fixture deadlines total 26 seconds, excluding cleanup and scheduling overhead. |
| RED/GREEN quality | Meaningful coverage, with the timing and partial-resume gaps described above. |
| Existing calibration | Independently confirmed 17 increased gate weights and 129 changed existing reference entries. No existing numeric reference component decreased. |
| 300-second budget | Unchanged. The reported 297-second prediction leaves limited margin and requires actual candidate-bound 3B verification. |

## Evidence limitations

This was a read-only review. I inspected the committed diff, production callers, Windows resume behavior, cleanup finalization, tests and calibration tables. I also evaluated the committed retry and cleanup helpers in memory.

The Graphify launcher failed and its escalation request was rejected. I used the existing graph data directly. I did not run live provider calls, execute the full test suite or modify files. The original two-run JUnit measurements were unavailable in the inspected gate receipts, so their exact per-file maxima remain independently unverified.

**Closure recommendation:** Resolve F1 and F2 before resealing. Correct F3 and F4, then perform independent re-review and candidate-bound 3B on Python 3.11 and 3.14.

## Verdict — Request changes

