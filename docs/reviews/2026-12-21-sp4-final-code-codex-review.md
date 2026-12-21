# SP4 independent stage-2 review

**Code verdict — REQUEST CHANGES**

Reviewed HEAD `2b8c6395a2713971590a93465c0f2acce6419941` against `4f399307e099ecd7906bb7bfc094c5c22052c22b`.

The scoped diff contains 105 files, 39,037 additions and 1,608 deletions. I found **three confirmed P1 issues, one confirmed P2 issue and one plausible P2 issue**.

No repository files were changed.

## 1. Confirmed findings

| ID | Severity | Finding | Related ledger |
|---|---|---|---|
| S2-01 | P1 | Worker can send after recipient approval expires | F04 |
| S2-02 | P1 | Midnight rollover can bypass the daily invocation cap | F08 |
| S2-03 | P1 | Post-spawn exceptions can release consumed quota | F09 |
| S2-04 | P2 | Worker thread-start failure breaks shutdown | F04 |

### S2-01 — P1 — Recipient authorization goes stale before spawn

**Locations**

- `src/superbrain/application/_skill_review_exec.py:304–320`
- `src/superbrain/storage/_skill_review_fence.py:403–448`
- `src/superbrain/domain/improvement/review_input.py:228–255`

**Failing scenario**

1. A review contains material previously disclosed to recipient A. Recipient B has a valid approval expiring shortly.
2. Owner-thread preflight authorizes B and constructs the outbound payload.
3. The approval expires during workspace or harness preparation.
4. The background worker executes its final launch barrier.
5. The barrier accepts the job because the session, source ACL, reservation and general review flags remain valid.

The worker barrier receives neither the target recipient profile nor the selected send branch. It cannot repeat the approval-expiry check at `review_input.py:238`. It also omits the complete lineage-egress check at lines 213–224.

The synchronous path rebuilds the live context at `_skill_review_exec.py:325–344`. The production background path returns earlier at line 315.

**Invariant.** Every outbound item must remain authorized for its exact recipient under current source policies immediately before transmission.

**Lenses.** 4, 6, 8.

**Test evidence.** `tests/integration/test_sp4_review_input.py:200` exercises approved-recipient filtering. The daemon barrier test at `test_sp4_remed_b_review_flow.py:282` does not establish that an approval expiring between preparation and worker launch is rejected.

**Adjacent variants.** Approval revocation, account retargeting, source-repo egress withdrawal, newly unknown lineage, mixed resend/new-recipient payloads and expiry during executable verification.

### S2-02 — P1 — A reservation from yesterday can authorize today's invocation without consuming today's quota

**Locations**

- `src/superbrain/storage/_skill_review_fence.py:414–436`
- `src/superbrain/application/_skill_review_context.py:235–258`
- `src/superbrain/application/_skill_review_lifecycle.py:184–226`
- `src/superbrain/storage/_policy_skill_review.py:68–73,313–318`

**Failing scenario**

With a daily limit of one:

1. Job A reserves its invocation immediately before UTC midnight on D1.
2. The worker reaches its final launch check after midnight on D2.
3. The barrier finds one remaining invocation on D2 and allows launch.
4. Settlement updates the existing invocation without changing its `utc_day`.
5. Job B is admitted on D2 because the D2 count remains zero.

Two invocations can consequently launch on D2 despite a cap of one.

The owner-side reservation function implements rollover. The later worker barrier only checks availability. No corresponding reservation transfer occurs there.

**Invariant.** An invocation must consume a reservation for the UTC day on which it is authorized to launch.

**Lenses.** 1, 2, 4, 7.

**Test evidence.** `test_sp4_review_admission.py:2202,3359,3894` covers several rollover and recovery scenarios. `test_sp4_remed_b_review_flow.py:755` covers quota controls. The uncovered boundary is midnight **after** successful reservation and **before** actual launch.

**Adjacent variants.** Midnight during profile verification, simultaneous D2 admission, rollover followed by spawn failure, restore locks on either day and crash recovery between reservation transfer and launch.

### S2-03 — P1 — Post-spawn exceptions are classified as unspawned

**Locations**

- `src/superbrain/adapters/harness/review_profile.py:314–334`
- `src/superbrain/adapters/harness/_isolated_home_pin.py:296–333`
- `src/superbrain/composition/_daemon_review_worker.py:212–224`
- `src/superbrain/application/_skill_review_finish.py:267–281`
- `src/superbrain/application/_skill_review_lifecycle.py:323–330`

**Failing scenario**

1. The harness starts, processes the supplied review and produces valid output.
2. Isolated-home cleanup fails.
3. `GuardedReviewRunner.run()` raises `pinned_config_cleanup_incomplete` from its `finally` block.
4. The daemon worker catches the exception and manufactures a result with `spawned=False`.
5. Finalization requests `counted=False`. The provider settlement can record zero complete usage.

The external invocation has already occurred. Cleanup failure cannot establish that no invocation occurred.

**Direct supporting evidence.** `tests/integration/test_sp4_review_host_profile.py:12807–12822` explicitly exercises successful spawn followed by cleanup failure and expects the exception. The worker's exception handler discards that distinction.

**Invariant.** Once external execution may have begun, accounting must retain the invocation and unknown cost until authoritative usage evidence establishes otherwise.

**Lenses.** 1, 4, 7, 8, 10.

**Adjacent variants.** Timeout followed by cleanup failure, output verification exceptions, pipe-reader thread-start failure after process resume, process-tree cleanup exceptions, synchronous execution and late usage settlement.

### S2-04 — P2 — Failed worker startup leaves an unjoinable thread

**Locations**

- `src/superbrain/composition/_daemon_review_worker.py:61–71,230–235`
- `src/superbrain/composition/_daemon_session.py:526–533`

**Failing scenario**

After preparing and reserving a review, the daemon publishes `_pending` and `_thread` before calling `worker_thr.start()`. If thread creation raises `RuntimeError`, no rollback or terminal settlement runs.

The shutdown path subsequently calls `join()` on the thread that never started.

**Independently reproduced** using the checkout's worker class in an isolated, in-memory fault-injection probe.

```text
step: can't start new thread pending: True drained: False
join: cannot join thread before it is started
```

**Invariant.** Failed thread creation must leave a recoverable execution state with no unjoinable worker and no abandoned prelaunch reservation.

**Lenses.** 1, 5, 7.

**Adjacent variants.** Failure immediately after reservation, concurrent stop, restore rebind, repeated startup failure, teardown following failed startup and initialization of bounded-pipe helper threads.

## 2. Plausible finding requiring confirmation

### S2-05 — P2 — Final launch barrier lacks the complete running lease

**Locations**

- `src/superbrain/application/_skill_review_exec.py:312–320`
- `src/superbrain/storage/skill_review.py:68–100`
- `src/superbrain/storage/_skill_review_fence.py:360–448`
- `src/superbrain/storage/_skill_review_tx.py:236–251`

The reservation path checks the running `JobLease`, and terminal settlement compares `lease_id`, attempt and writer epoch. The worker launch barrier receives only job ID, attempt and writer epoch. It does not verify the current kernel job state or lease ID.

**Potential failing scenario.** A running job becomes cancelled after preparation while its policy reservation remains reserved. The stale worker passes its launch barrier and sends material. A subsequent terminal transaction rejects its stale lease, after the external effect.

**Invariant.** A worker must possess the exact current running lease when it initiates an external effect.

**Lenses.** 4, 5, 6.

**Adjacent variants.** Cancellation during staging, replacement lease on the same attempt, retry, daemon recovery and restore while the worker is blocked.

**Confidence boundary.** The missing check is confirmed. I did not establish a reachable production cancellation interleaving that preserves all the other barrier conditions. I therefore exclude this from the confirmed blocker count.

## 3. Review-lens coverage

| Lens | Result |
|---|---|
| 1. Crash between durable steps | Findings S2-02 through S2-04 |
| 2. Restore and migration rewind | Examined quota rollover, restore locks, marker retention and migration epoch propagation. S2-02 remains open. |
| 3. Version fences | Examined schema admission and migration handling. No additional confirmed finding. |
| 4. Every path to the invariant | S2-01 through S2-03, plausible S2-05 |
| 5. Concurrency and shutdown | S2-04, plausible S2-05 |
| 6. Authority and scope | S2-01, plausible S2-05 |
| 7. Fail closed at limits | S2-02 through S2-04 |
| 8. Actual disclosure and recipient | S2-01 and S2-03 |
| 9. External environment | Examined pinned launch, process containment, cleanup and executable verification paths. |
| 10. Evidence and oracles | Existing cleanup test establishes the exception underlying S2-03. Independent fault injection confirms S2-04. |
| 11. Document consistency | F04, F08 and F09 closure statements exceed what the reviewed production paths establish. |

## 4. Scope and limitations

**Read and traced**

- The complete `review-lens` skill, relevant specification clauses and F01–F19 ledger entries.
- Production profile resolution, receipt verification, build-digest allowlisting and selected probe build checks.
- Review preparation, recipient approval, provenance, worker launch, reservations, quota and settlement.
- Selected promotion, default-switch, activation, pin, approval-grant and reconciliation paths.
- Review restore hooks, migration epoch handling, shutdown and JSON depth checks.
- Relevant integration tests and selected earlier review material.

**Not exhaustively reviewed**

- Every line of the 105-file diff.
- Every historical December review and fix note.
- Every platform-specific process-containment implementation, promotion variant, complete M2 script and CI aggregation branch.
- All restore permutations through executable fault injection.

Graphify's launcher failed. I used the checked-in graph directly for source navigation. I did not run pytest, native harnesses or the full gate suite. The only executed behavioral reproduction was the isolated worker-start failure probe.

The five accepted JSON-depth review points and timing items T1–T7 are excluded. Native O9/M2 evidence, hosted CI and merge are outside this code verdict.

## 5. Sign-off requirements

Before code approval, close S2-01 through S2-04 with independent regression tests covering the actual daemon worker and settlement paths. Resolve S2-05 through a production-reachable cancellation test or a demonstrated invariant preventing that interleaving.

The existing F04, F08 and F09 closure evidence should be retained and extended with these adjacent cases.

REQUEST CHANGES