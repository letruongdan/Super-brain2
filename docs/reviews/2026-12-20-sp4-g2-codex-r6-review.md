# SP4 G2 — Independent review R6

**Branch** `sp4_review_promotion`
**HEAD** `8e0fe40f` · **Parent** `68b392e1`

**Result — 0 P1, 0 P2, 1 P3.** Two R5 findings are closed. One is partially resolved.

## 1. R5 closure assessment

| Finding | Assessment | Evidence |
|---|---|---|
| R5-F1 | **Closed** | Both new cases independently detect their intended mutations. |
| R5-F2 | **Partially closed** | Strict ordering and ordinary timeout recovery work. A fallback failure can still abandon subsequent processes. |
| R5-F3 | **Closed** | Reproduced four precedence failures. The corrected note distinguishes the separate bounded-retry failure. |
| Calibration | **Confirmed** | Pytest collected 19 cases, matching `REFERENCE_CALIBRATION`. |

## 2. Remaining finding

### R6-F1 · P3 — Cleanup fallback failure can abandon remaining processes

**Location** `tests/integration/test_sp4_g2_deadline_readiness.py:224–230`
**Related claim** `docs/reviews/2026-12-20-sp4-g2-deadline-readiness-fix-note.md:225`

**Invariant** Every subprocess created by a test helper must receive bounded cleanup independently of failures encountered while cleaning up another subprocess.

**Lens** 5 — Concurrency, shutdown and cutoffs.

The new handler correctly catches `communicate()` timeouts. However, exceptions from `kill()` or `wait(timeout=10)` escape the loop immediately.

I reproduced both failure paths through in-memory fault injection.

| Injected condition | Processes created | Processes receiving cleanup |
|---|---:|---:|
| Both `communicate()` calls time out, fallback succeeds | 2 | 2 |
| First fallback `wait()` times out | 2 | 1 |
| First `kill()` raises `PermissionError` | 2 | 1 |

**Concrete failure scenario** The first child exceeds its communication deadline. Its termination is requested, but the bounded wait also expires. The exception exits the loop, leaving the second child blocked on stdin without an explicit cleanup attempt.

**Recommendation** Isolate each process's complete cleanup sequence, retain cleanup errors, and propagate them after attempting cleanup for every process.

**Adjacent variants** Multiple same-tick replacement processes, termination errors, fallback wait timeouts, communication errors, partial creation and identity lookup failures.

## 3. Mutation verification

I executed all 13 precedence cases against HEAD and three in-memory mutations.

| Implementation | Failed cases | Result |
|---|---:|---|
| Unmodified HEAD | 0/13 | PASS |
| Drop containment guard | 1/13 | Detected |
| Observe only recorded identities | 1/13 | Detected |
| Resume guard before observation | 4/13 | Detected |

The containment mutation failed exactly `runner_uncontained_cleanup_passed`. The recorded-only mutation failed exactly `survivor_runner_only`.

Both new oracles are non-vacuous.

The resume mutation reproduced precisely the four documented precedence failures.

- `survivor_partly_resumed`
- `survivor_never_resumed`
- `survivor_foreign`
- `foreign_partly_resumed`

## 4. Ordering and calibration

Strict timestamp ordering is resolved for every successfully returned pair.

- An equal timestamp followed by a later timestamp returned processes 1 and 3, with all three receiving cleanup.
- Exhausting all five replacement attempts raised `AssertionError`, with all six processes receiving cleanup under normal cleanup conditions.
- Distinct PID enforcement remains intact.

Pytest independently collected **19 cases**, comprising six ordinary cases and thirteen parametrized cases. The calibration entry at `tests/architecture/test_sp4_remed_e_gate_f19.py:496` agrees. The retained 24,800 ms reference and 34,720 ms gate weight are unchanged.

## 5. Verification boundary

I reviewed the complete requested diff and all eleven review lenses. The commit changes only tests and documentation. No additional production defect was identified.

Verification used Python 3.14, isolated pytest collection, in-memory mutations and injected subprocess failures. The read-only environment required bypassing the precompile hook. I did not independently rerun the filesystem-dependent bounded-retry integration test, timing campaign or dual-Python gates.

No repository files were modified.

**Verdict — Approve with findings.**