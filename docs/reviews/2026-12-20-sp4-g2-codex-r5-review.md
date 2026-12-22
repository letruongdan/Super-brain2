# SP4 G2 — Independent review R5

**Branch** `sp4_review_promotion`
**HEAD** `68b392e1` · **Parent** `f2358be8` · **Baseline** `b5338901`

**Result — 0 P1, 0 P2, 3 P3.** Both R4 production concerns are resolved. Three non-blocking issues remain in test robustness and verification evidence.

## 1. R4 remediation assessment

| Item | Assessment |
|---|---|
| R4-F1 — Partial resume bypasses survivor evaluation | **Closed** |
| R4-F2 — Recovery pair depends on PID allocation | **Closed** for PID allocation |
| Consolidated fixture verdict | **Correct** |
| Retry loop, loader and host paths | **Unchanged from R4, sound** |
| Calibration values | **Consistent** |
| Claimed mutation results | **Partially reproduced** |

## 2. Findings

### R5-F1 · P3 — Uncontained precedence case does not independently exercise containment

**Location** `tests/integration/test_sp4_g2_deadline_readiness.py:465–471, 503–509`

**Invariant** Each independent reason for rejecting evidence must have an oracle that detects removal of its guard.

**Lens** 10 — Evidence and oracles.

The `runner_uncontained` case initially constructs an uncontained result with successful cleanup. Its subsequent `replace()` changes cleanup to failed, making both rejection conditions true.

I removed the containment condition from `_fixture_deadline_verdict` in memory. **All 11 precedence cases still passed.**

A regression accepting an uncontained result with successful cleanup would therefore escape this test. The existing host-profile test at lines 990–1004 exercises `_evaluate_deadline_cleanup`, which is a separate entry point.

**Recommendation** Preserve the original successful cleanup observation and expect `job_containment_unavailable`. Retain a separate combined-failure case if desired.

**Adjacent variants** Uncontained with missing identities, successful cleanup, failed cleanup with a specific detail, and an otherwise valid recorded pair.

### R5-F2 · P3 — Recovery helper can abandon cleanup after the first timeout

**Location** `tests/integration/test_sp4_g2_deadline_readiness.py:200–218`

**Invariant** Every subprocess created by a test helper must receive bounded cleanup even when another subprocess fails to exit.

**Lens** 5 — Concurrency, shutdown and cutoffs.

Keeping both processes alive resolves PID reuse. However, the sequential `communicate(timeout=10)` calls share one `finally` block without per-process exception handling.

If the first call raises `TimeoutExpired`, the second process receives no explicit cleanup. The first process also receives no termination fallback.

I reproduced this with an injected timeout. The recorded cleanup calls were `[1]` for two created processes.

Strict timestamp ordering is also asserted rather than guaranteed by the construction. Distinct live PIDs alone do not establish distinct creation timestamps.

**Recommendation** Ensure cleanup is attempted for every created process, with bounded termination and reaping after timeout. Establish strict timestamp ordering independently of PID uniqueness.

**Adjacent variants** Second spawn failure, identity lookup failure, either child timing out, equal creation timestamps and both children timing out.

### R5-F3 · P3 — Recorded mutation count is not reproducible as described

**Location** `docs/reviews/2026-12-20-sp4-g2-deadline-readiness-fix-note.md:216, 221`

**Invariant** Verification claims must identify a reproducible mutation and accurately report its observed failures.

**Lenses** 10 — Evidence and oracles, 11 — Document consistency.

The fix note claims that moving the resume verdict before survivor evaluation fails five precedence cases.

I moved the existing resume guard immediately before the combined observation. Four cases failed.

- `survivor_partly_resumed`
- `survivor_never_resumed`
- `survivor_foreign`
- `foreign_partly_resumed`

`own_partly_resumed` still correctly returns `deadline_before_resume`.

The mutation is genuine and detects the original defect. The documented count needs correction or the exact alternative mutation that produced five failures.

**Adjacent variants** Resume before deadline enforcement, provenance before observation, omitted recorded identities and omitted runner identities.

## 3. Verdict precedence verification

I exercised the HEAD implementation against **768 generated combinations** with injected observations. All matched the expected decision sequence.

| Priority | Condition | Expected outcome |
|---:|---|---|
| 1 | Runner containment or cleanup failure | Existing runner-specific detail |
| 2 | Missing recorded pair | `missing_fixture_tree_identities` |
| 3 | Survivor | `process_tree_survived` |
| 3 | Unverifiable identity | `process_identity_unverifiable` |
| 4 | Deadline unenforced or exit code present | `deadline_not_enforced` |
| 5 | Foreign or incorrectly ordered pair | `fixture_tree_identity_mismatch` |
| 6 | Never or partially resumed | `deadline_before_resume` |
| 7 | All requirements satisfied | `ok_win32_job_resumed_contained_nN` |

The implementation preserves successful detail formatting and deduplicated identity counts. It strengthens the previous fixture behavior by evaluating survivor and unverifiable evidence before resume and deadline verdicts.

The observation receives the combined runner and recorded identities exactly once whenever the first two priority checks permit it.

### Mutation verification

| In-memory mutation | Failed precedence cases |
|---|---:|
| Unmodified HEAD | 0/11 |
| Resume before observation | 4/11 |
| Remove containment guard | 0/11 |
| Observe only runner identities | 3/11 |
| Observe only recorded identities | 0/11 |

The observation fake genuinely detects omitted recorded survivors. A runner-only survivor or additional launcher identity would improve coverage of the opposite direction.

## 4. Whole G2 assessment

Reviewing the cumulative change since `b5338901` confirmed the following.

- **Fixture retries** remain bounded at 1, 5 and 20 seconds, with separate identity filenames and registration of verified files.
- **Identity loading** distinguishes proven absence from invalid, unsafe and physically replaced evidence.
- **Provenance** requires both identities to belong to the observed job and strictly orders their timestamps.
- **Real hosts** retain the three-attempt maximum at 0.25 seconds and retry only the explicit pre-spawn outcome.
- **Runner classification** correctly distinguishes `deadline_before_spawn` from ordinary spawn failure.
- **Calibration** remains consistent at 24,800 ms retained maximum, 17 cases and 34,720 ms gate weight. The test file contains six ordinary cases plus eleven parametrized cases.

I found no new blocking production defect across the eleven review lenses.

## 5. Verification boundary

I inspected both requested diffs, the R4 review, the remediation note and the relevant implementation paths. I ran the precedence cases, generated matrix, mutation checks and injected cleanup failure in memory using Python 3.14.

The virtual-environment launcher was inaccessible under the sandbox, so I used the system interpreter with the repository dependencies. I did not rerun the full integration suite, CPU-load campaign or dual-Python 3B gates. No repository files were modified.

The remaining reseal and dual-Python 3B acceptance gates remain separate from this review.

**Verdict — Approve with findings.**