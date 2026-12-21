# Codex review: gate timing policy (three rounds, verbatim)

---

# Round 1

## Independent review

**4 findings — 1 P1, 3 P2.** The change implements the central timing decision, but the benchmark evidence checks, remaining speed assertions, wake-test coverage and CI limits need correction.

### F1 · P1 — Deadline status bypasses wire correctness checks

**Location:** `scripts/perf_gate.py:235–240`, `tests/integration/test_kernel_performance.py:257–270`

A wire sample with `status="deadline_exceeded"` bypasses every validity check except the wire-size range.

I exercised the actual evaluator functions in isolation with valid local buckets. All three counterexamples returned `accepted=True` with no refusal reasons.

| Wire evidence | Actual verdict |
|---|---|
| `wire_bytes=1`, no filter evidence | Accepted |
| `filter_ran=False`, `rejected_before_filter=True` | Accepted |
| `redacted_count=0`, `positive_control_preserved=False` | Accepted |

The real collector requires filter timestamps at `scripts/perf_probe.py:447–450`, which limits exposure to the first two cases. However, the evaluator itself accepts them, and a completed but incorrect filter followed by a later request deadline can also escape validation.

The new negative test covers zero bytes only.

**Invariant:** A deadline may excuse unavailable completion results only when the evidence establishes that the intended workload was exercised and contains no contradictory correctness evidence.

**Lens:** 7 — Fail closed at limits and on the unknown. 10 — Evidence and oracles.

**Adjacent variants:** Missing filter markers, premature rejection, truncated corpus, invalid timestamps, deadline after successful filtering, failed positive control and missing redaction evidence.

### F2 · P2 — Machine speed still fails functional gate tests

**Locations:**

- `tests/integration/test_sp4_skill_promotion_content_wrappers.py:480,571–572`
- `tests/integration/test_sp3_skill_delivery.py:189,233`
- `tests/integration/test_i4_a1_a2_job_lifecycle.py:1001,1436`

The content-wrapper test can obtain exactly the expected result from a linear implementation and fail because execution took 251 ms. Its larger-input sibling also enforces 700 ms.

The lifecycle tests request a two-second shutdown grace but independently require completion under one second. A clean shutdown taking 1.1 seconds fails both assertions.

These existing checks remain reachable through the default gate and contradict the new policy in `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md:39`.

**Invariant:** Functional correctness must survive machine-dependent latency unless an independently specified behavioral deadline is violated.

**Lens:** 4 — Every path to the same invariant. 11 — The document agrees with itself.

**Adjacent variants:** SP3 selection latency targets, parser stress tests, absolute runtime assertions alongside scaling checks, shutdown and client observation budgets. Preserve genuine behavioral deadlines and correctness assertions.

### F3 · P2 — The T6 justification does not hold across all uses

**Location:** `tests/integration/test_i4_a1_a2_job_lifecycle.py:90,1236,1452–1467,1547–1584,1618,1981,2182`

**The universal T6 claim is false.**

The original failing A1.1 case at line 245 uses an idle doctor-only daemon without client pokes. Its rationale is substantially stronger than the rationale for sharing the widened constant across every other case.

| Case | Other wake opportunity |
|---|---|
| P2.8 | Continuing maintenance retries |
| P2.10 | Explicit 450 ms periodic schedule |
| P2.11 | Explicit 450 ms schedule and retry cadence |
| P2.12 | 700 ms schedule and controlled clock transitions |

For example, a regression that loses the initial scheduled wake and falls back to an owner-loop retry after ten seconds can satisfy P2.10's eventual second-run assertion. It previously failed the five-second observation bound. The separate 24-hour wait assertion exercises another parametrized branch.

Some of these tests already had alternative wake opportunities under the old limit. The wider limit expands the interval in which delayed recovery can conceal a regression.

**Invariant:** A test claiming to establish a particular wake mechanism must distinguish that mechanism from eventual progress caused by another wake source.

**Lens:** 5 — Concurrency, shutdown and cutoffs. 10 — Evidence and oracles.

**Adjacent variants:** Startup completion, lost lease acknowledgement, claim and settlement retries, GC recovery, periodic scheduling and backward-clock transitions. Use the wider observation bound while independently asserting the expected wake or scheduled deadline.

### F4 · P2 — CI watchdog can terminate an otherwise valid worker

**Location:** `.github/workflows/ci.yml:23,264,568`, `scripts/gate.py:68,1689–1700`

The 30-minute CI limit covers the entire worker. The 1,200-second gate clock starts **after** the internal `uv sync`, which independently permits 600 seconds.

| Operation | Example duration |
|---|---:|
| CI checkout, environment and initial sync | 90 s |
| Gate worktree sync | 550 s |
| Correct gate execution | 1,180 s |
| **Total before evidence upload** | **1,820 s** |

Every individual operation remains within its permitted limit. CI nevertheless cancels the worker before completion.

The change note's assertion that the CI limit covers the gate plus setup is therefore unsupported. The existing Windows M1 path has the same structural issue because its 60-minute watchdog equals its internal 3,600-second budget.

**Invariant:** The outer watchdog must accommodate permitted setup, execution, cleanup and evidence publication.

**Lens:** 5 — Concurrency, shutdown and cutoffs. 9 — The world outside the daemon.

**Adjacent variants:** All three worker platforms, Windows M1, worktree creation, dependency installation and artifact upload. The aggregate jobs have a separate execution path and do not automatically require the worker's 1,200-second allowance.

## Additional checks

- The default gate and aggregate correctly distinguish the 300-second warning from the 1,200-second refusal boundary.
- Collection and pytest receive the enlarged shared deadline.
- The T8 backlog tests retain functional and idempotency checks.
- No `src` changes appeared in the diff.
- `git diff HEAD --check` passed.
- The change note's lens table misnumbers lenses 5–8 relative to the repository skill.

**Verification limits:** Read-only review. No full suite or live benchmark was run. Graphify failed to launch and its elevated retry was denied. Direct benchmark-module import lacked `ntsecuritycon`, so the counterexamples used the evaluator functions extracted from the working-tree source.

**REQUEST CHANGES**
---

# Round 2

## Round 2 confirmation

| Finding | Verdict | Evidence |
|---|---|---|
| **F1 · P1** | **Not closed** | `scripts/perf_gate.py:234–240,254–263` now rejects missing filter markers and incorrect completion results, but still accepts contradictory workload evidence. |
| **F2 · P2** | **Partially fixed, honestly documented** | Change note line 51 explicitly acknowledges partial remediation. `docs/deferred-work.md:54` records B7 as open, and the parallel-development plan line 39 explicitly identifies the exception. |
| **F3 · P2** | **Closed** | `tests/integration/test_i4_a1_a2_job_lifecycle.py:90–91,246` confines the 30-second allowance to A1.1. Every other wake test retains five seconds. |
| **F4 · P2** | **Closed** | `.github/workflows/ci.yml:23,264,568` allows 45 minutes. `.github/workflows/windows-m1.yml:16` allows 90 minutes. After sync and execution budgets, respectively 15 and 20 minutes remain for surrounding work. |

### F1 — Remaining counterexamples

I exercised the revised evaluator functions in isolation with valid local buckets, valid filter markers, ordered timestamps and absent completion results.

| Deadline sample modification | Actual verdict |
|---|---|
| `filter_ran=False` | Refused |
| `redacted_count=0` | Refused |
| `wire_bytes=1, filter_bytes=1` | **Accepted** |
| `filter_bytes=0` | **Accepted** |
| `elapsed_ns=-1` | **Accepted** |

The collector records `filter_bytes` even when filtering raises (`scripts/perf_probe.py:131–134`). The evaluator ignores that evidence. A one-byte request cannot establish that the intended near-1 MiB workload was exercised.

**Invariant:** Deadline tolerance requires affirmative evidence of the intended workload and internally consistent measurements.

**Lenses:** 7 — Fail closed at limits and on the unknown. 10 — Evidence and oracles.

**Adjacent variants:** Missing or zero filter size, truncated corpus, impossible envelope-to-filter size relationships, negative elapsed time and elapsed time inconsistent with timestamps.

This is residual F1 scope, not a new finding.

## New problems caused by the fixes

None identified.

## Verification limits

Read-only review. `git diff HEAD --check` passed. Targeted evaluator checks used functions extracted from the working-tree source. Graphify failed to launch and its elevated retry was rejected. No full suite, live benchmark or hosted CI run was performed.

**REQUEST CHANGES**
---

# Round 3

## Round 3 — F1 only

**F1 · P1 — Partially closed.** All original Round 2 counterexamples are fixed, but the impossible envelope-size variant remains open.

| Deadline sample | Observed verdict |
|---|---|
| Missing or zero `filter_bytes` | Refused |
| Truncated corpus (999,999 bytes) | Refused |
| One-byte request and filter | Refused |
| `filter_bytes > wire_bytes` | Refused |
| `filter_bytes == wire_bytes` | **Accepted** |
| One byte of envelope overhead | **Accepted** |
| Negative or inconsistent elapsed time | Refused |
| Valid slow sample, with or without completion results | Accepted with warning |

### Remaining F1 issue

`scripts/perf_gate.py:265` permits `filtered <= size`. The MCP frame constructed at lines 136–147 requires 104 bytes of JSON envelope overhead around its arguments. The new positive fixture at `tests/integration/test_kernel_performance.py:258–262` itself assumes only one byte of overhead.

**Invariant:** Deadline tolerance requires internally consistent evidence of the intended workload.

**Lenses:** 7 and 10.

**Recommendation:** Derive the minimum envelope overhead from the actual frame builder and use a realistic positive fixture. Also require an integer `elapsed_ns`, since Python currently accepts `True == 1`.

### Genuine slow daemon regression

**None identified.** `scripts/perf_probe.py:131–134` preserves filter size on exceptions, and lines 447–450 replace request elapsed time with the exact filter timestamp difference. Both completed and interrupted slow samples remain admissible with correct evidence.

No separate new P1/P2 identified.

### Verification limits

Read-only review. `git diff HEAD --check` passed. Evaluator checks ran against extracted working-tree functions. Graphify failed to launch and its elevated retry was rejected. Direct module import lacked `ntsecuritycon`. No live benchmark or full suite was run.

**REQUEST CHANGES**