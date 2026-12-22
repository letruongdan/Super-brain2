# Independent review — REQUEST CHANGES

Reviewed `fa3f4012..97f6bf0d` in the context of `69373651..97f6bf0d`, against the approved simplification proposal and the hard-stop rule.

**Six findings closed, two remain open.** I found additional weaknesses in launch progress, regression evidence and documentation.

Read-only inspection throughout. No files changed, tests executed, network requests or model calls. Graphify's launcher failed, so I followed the local diffs and referenced source files directly.

## 1. Previous findings

| ID | Status | Evidence |
|---|---|---|
| R3-01 | **CLOSED** | `_daemon_review_worker.py:86–100` removes the decision timeout and late-answer distinction, as approved. |
| R3-02 | **CLOSED** | `_daemon_review_worker.py:159–163` calls `begin_stop()` before answering. The generation and stopping checks prevent a subsequent grant. |
| R3-03 | **CLOSED** | `_skill_review_exec.py:324–345` requires every selected candidate to remain present in the freshly loaded, pinned snapshot. |
| R3-04 | **OPEN** | The spy now exercises the callback, but the tests do not establish that the production runner enforces it. Several negative cases can pass without reaching their intended check. |
| R3-05 | **OPEN** | Both task launches receive a supplied environment, but M2 reads the account file twice. The second read does not establish equality with the configuration digest already verified. Local settings remain enabled. |
| R3-06 | **CLOSED** | `_receipt_verify.py:182–213` derives both auxiliary models through the shared reader. The compiled-host fixture now writes the documented three-key input. |
| R3-07 | **CLOSED** | `_receipt_verify.py:188–201` enforces the exact key set, types, endpoint and budgets. The strict JSON parser rejects duplicate keys. |
| R3-08 | **CLOSED** | `_receipt_verify.py:187` uses the pinned reader. `_profile_config_checks.py:116–122,447–488` checks the file and ancestor path. The new test covers a linked parent. |

## 2. Findings

### R4-01 — P2 — CONFIRMED — M2 can launch with settings different from the verified configuration

**Locations**

- `scripts/_m2_helpers.py:378–383,483–488,515–525`
- `scripts/rehearse_m2.py:2302–2309,2548,3377`
- `src/superbrain/adapters/harness/_profile_digest.py:144–159`
- `src/superbrain/adapters/harness/_profile_config_checks.py:329–333,335–385`

**Failure scenario**

1. M2 loads configuration A with an output budget of `4096`.
2. `build_native_o9_review_context()` verifies its configuration digest against the receipt.
3. The owner changes the output budget to `8192`, leaving the account, endpoint and model unchanged.
4. `rehearse_m2.py:2309` reads the file again.
5. The recipient comparison succeeds. Both task launches receive configuration B.

The budgets participate in `profile_config_digest`. The second read validates budget syntax and recipient identity without comparing that configuration digest again.

This is a definite divergence from the approved requirement to pass the already verified settings to the tasks. Token or model rotation alone would be refused by the second comparison.

**Invariant:** Every native task must consume the effective configuration whose identity was verified against the receipt.

**Lenses:** 4, 6, 7, 9, 11.

**Adjacent variants:** Adding or removing either optional budget, changing both budgets, replacement between reads, and simultaneous profile resolution by the daemon.

### R4-02 — P1 — PLAUSIBLE — Native task settings can still acquire unverified provider configuration

**Locations**

- `scripts/_m2_helpers.py:386–388,849–868,891–899,974–982`
- `scripts/_m2_helpers.py:1364–1374,1454–1463,1603–1605`
- `scripts/rehearse_m2.py:2042–2044,2546–2548,3373–3377`

Both native task commands retain:

```text
--setting-sources local
```

They execute inside an existing repository. The environment filter removes inherited `ANTHROPIC*` and `CLAUDE*` variables, but local settings constitute a separate configuration source.

**Failure scenario**

A clean repository contains a tracked `.claude/settings.local.json` that supplies an alternate provider selector or credential absent from the approved settings. Repository cleanliness checks do not establish that this tracked file is empty or compatible with the approved recipient.

The task can therefore expose an additional configuration source to Claude after the script has filtered the parent environment.

The additional source is confirmed. Whether the installed host actually selects another account or provider requires native precedence evidence, which this review was prohibited from obtaining.

**Invariant:** Every effective source capable of selecting the native recipient must be bound to the approved recipient.

**Lenses:** 4, 6, 8, 9.

**Adjacent variants:** Tracked local credentials, provider selectors, local model selection, settings introduced between the two tasks, and interaction with the interactive home.

### R4-03 — P2 — CONFIRMED — The last-boundary tests cannot detect removal of the production callback

**Locations**

- `tests/support/sp4_remed_fixtures.py:547–564`
- `tests/integration/test_sp4_review_launch_owner_gate.py:88–112,158–193,197–233`
- `src/superbrain/adapters/harness/review_profile.py:403–425`

The new tests successfully exercise the callback through `SpyReviewRunner`. The production runner independently decides whether to call it.

**Failure scenario**

Remove the callback invocation at `review_profile.py:417–423`, leaving the spy and application code unchanged.

The new launch tests still use the spy's implementation. They continue to reject changes introduced between the two checks, while the production runner can proceed to spawn without that final authorization.

A repository-wide search for `prelaunch_gate` in tests found references only in the spy fixture.

**Invariant:** Regression evidence for the final external-effect boundary must detect removal of authorization from the actual boundary.

**Lenses:** 4, 8, 10.

**Adjacent variants:** Bound and unbound runner profiles, custom spawn functions, executable verification delays, refusal exceptions and the real bounded-process entry point.

### R4-04 — P2 — CONFIRMED — Negative launch tests can pass for unrelated reasons

**Locations**

- `tests/integration/test_sp4_review_launch_owner_gate.py:79–112,197–233,353–391`
- `src/superbrain/application/_skill_review_exec.py:306–319`

There are two independent weaknesses.

**First**, the `receipt_old` case advances the clock by ten days. That also invalidates the reservation's UTC day. Removing the receipt-age verification can leave the test passing through `quota_exhausted`.

**Second**, the `last_check` synchronization records that the runner was reached and the mutation executed, but `drive()` never requires those events to have occurred. Several cases assert only `runner.calls == 0`.

Consequently, an earlier refusal can satisfy a test claiming to exercise a later boundary. The two-item provenance test similarly lacks an unchanged two-item positive control demonstrating that both items were selected and would have been transmitted.

**Invariant:** Each negative test must establish that the intended state transition occurred at the intended boundary and caused the refusal.

**Lenses:** 4, 7, 10.

**Adjacent variants:** Receipt expiration without midnight, approval expiration, cancellation, quarantine, early preparation failure, and unchanged multi-item selection.

### R4-05 — P2 — CONFIRMED — M2 tests do not establish receipt-to-task continuity

**Locations**

- `tests/integration/test_sp4_m2_rehearsal.py:265–293`
- `tests/integration/test_sp4_remed_d_m2.py:124–172`
- `scripts/rehearse_m2.py:2302–2309`

The new test passes a dictionary named `verified` directly to each launch helper. That dictionary contains only a token and model, omitting even the required endpoint. No receipt participates in the test.

**Failure scenario**

Keep both launch helpers unchanged while replacing the orchestration's verified configuration with another valid mapping.

The new test still passes because it checks serialization of its own supplied dictionary and filtering of selected ambient variables. It never exercises the orchestration that chooses the dictionary.

The existing native-context tests cover receipt admission separately. They do not establish continuity through the subsequent task launches.

**Invariant:** A test claiming approved-account execution must establish the relationship between the approved receipt and the configuration actually staged for execution.

**Lenses:** 4, 6, 8, 10.

**Adjacent variants:** Account rotation, budget-only rotation, missing endpoint, normal versus killed task, and local settings contributions.

### R4-06 — P3 — PLAUSIBLE — Continuous internal work can starve an unanswered launch indefinitely

**Locations**

- `src/superbrain/composition/_daemon_review_worker.py:86–100`
- `src/superbrain/application/owner_loop.py:497–508`
- `src/superbrain/application/_owner_loop_queue.py:73–103,106–134`

The owner empties its internal queue before calling `step_owner_work()`. Internal submissions append without an iteration budget in that loop.

**Failure scenario**

Capture submissions or other internal actions continually replenish the queue faster than the owner consumes it. The owner remains alive and processes work, but never reaches the review step. The worker remains inside `Condition.wait_for()` indefinitely.

This is a starvation possibility, not an unconditional deadlock. I did not establish sustained production traffic sufficient to reproduce it.

The owner-approved removal of the timeout is respected. The remaining question concerns whether the owner provides a progress guarantee to a published launch request.

**Invariant:** A waiting launch must eventually receive a decision while its owner remains operational, or be released by stop or restore.

**Lens:** 5.

**Adjacent variants:** Continuous capture traffic, slow internal actions, second-gate waits while profile handles are pinned, and shutdown during sustained queue pressure.

### R4-07 — P3 — CONFIRMED — The fix note overstates the implementation and mutation evidence

**Locations**

- `docs/reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md:21,34,57`
- `src/superbrain/application/_skill_review_finish.py:165–199`
- `scripts/rehearse_m2.py:2302–2309`

Three claims require correction.

| Claim | Evidence |
|---|---|
| Settings are read once. | The native context reads them at `_m2_helpers.py:483`, followed by another read at `rehearse_m2.py:2309`. |
| Each state change is made before the first and last checks. | The tests do not require every scheduled last-check mutation to execute. |
| Removing the first check is equivalent. | The outer check prevents runner entry. Without it, an already unauthorized job can enter the runner, perform setup and potentially raise before reaching the inner check. The shared exception handler then records a counted invocation. |

The last distinction remains observable even under the accepted conservative exception-accounting policy. That policy itself is excluded from the findings as requested.

**Invariant:** Documentation and mutation assessments must describe demonstrated behavior, including observable differences between execution paths.

**Lenses:** 5, 10, 11.

**Adjacent variants:** Runner setup failures, missing callback implementations, early refused jobs, and configuration changes between verification and staging.

## 3. Targeted checks without additional findings

### Shutdown and waiting

I found no unconditional circular wait in the reviewed worker mechanism.

- `begin_stop()` and `rebind_after_restore()` change the generation and notify waiters.
- `step(is_stopping=True)` invokes `begin_stop()` before answering outstanding requests.
- Repeated stop calls advance the generation without reopening admission.
- The gate executes outside the worker condition lock.
- `join()` releases that lock before joining and uses a bounded timeout.
- `_daemon_session.py:526–533` passes the remaining shutdown budget to the review worker.
- The review thread is explicitly daemonized.
- `owner_loop.py:536–559` handles unexpected owner-loop exit through shutdown and overrun handling.

The starvation scenario in R4-06 remains distinct from shutdown deadlock.

### Prepared versus reloaded candidates

I found no field that automatically invalidates an otherwise unchanged prepared item merely because time passes or an attempt is retried.

`_skill_review_context.py:104–131` copies persisted candidate identity, recorded time, content, provenance, lineage, holder and exposure evidence. The current clock and job attempt are absent from that equality comparison.

`_skill_review_provenance.py:296–404,438–465` reconstructs those fields from stored evidence. The task lineage is a `frozenset`, so incidental ordering does not invalidate equality.

Expiry, changed exposure and changed lineage legitimately affect eligibility under the approved design.

### Shared settings reader

The shared reader correctly handles the documented three-key configuration, derived auxiliary models, optional bounded budgets, unexpected keys, competing credentials, duplicate JSON keys and linked path components.

The M2 child environment also implements the approved case-insensitive removal of `ANTHROPIC*` and `CLAUDE*` variables. R4-02 concerns the remaining independent local configuration source.

## 4. Hard-stop disposition

Both affected areas already exceed the repository's hard-stop threshold.

| Area | Previous recorded total | Current review |
|---|---:|---:|
| Background review launch and accounting | ≥6 | ≥7 |
| Claude settings loading and native execution | ≥4 | ≥5 |

The owner should decide between simplification, feature removal or explicit risk acceptance before another remediation cycle. The previous approval covers the proposed simplification, but the implementation still departs from its verified-settings requirement.

I excluded all four owner-accepted risks and test-duration failures from the findings.

VERDICT: REQUEST CHANGES