# Round 7 independent review

**Verdict — Approve within the narrowed scope.**

**No P1/P2/P3 findings.**

Reviewed `70096f01..34497ff9` on `sp4_review_promotion`, including the latest commit, the six previous reviews, the fix note and all four changed Python files. Applied all 11 review lenses.

## 1. Scope assessment

I accept the narrowed guarantee.

One level-0 pytest invocation or gate run per checkout, including its cooperating shards and subprocesses, is a reasonable boundary. Excluding independent concurrent runs and semantic equivalence of restored bytecode is acceptable because the production integrity guard remains unchanged.

Round 7 closes R6-F1 through explicit rejection of relative cache prefixes.

## 2. Previous finding disposition

All **22 previous findings** are closed within the accepted scope.

| Finding | Status | Assessment |
|---|---|---|
| R1-F1 | Closed | Local and redirected level-0 targets covered. |
| R1-F2 | Closed | Timestamp, size, payload and invalidation mode handled. |
| R1-F3 | Closed | Independent inventory and digest oracle. |
| R1-F4 | Closed | Shared per-tree lock and bounded acquisition. |
| R1-F5 | Closed | Conftest-independent preparation and import-order refusal. |
| R1-F6 | Closed as documentation | Full-partition acceptance remains outstanding. |
| R2-F1 | Closed by scope | Independent optimized sessions excluded. |
| R2-F2 | Closed | Conservative importer readiness documented. |
| R2-F3 | Closed | Independent, nonempty target inventory. |
| R2-F4 | Closed | Explicit child preconditions and unconditional checks. |
| R2-F5 | Closed | Early canonical probe import refused. |
| R3-F1 | Closed by scope | Concurrency restriction accepted. |
| R3-F2 | Closed | Missing CLI cache makes repair necessary. |
| R3-F3 | Closed | Deliberate corruption isolated to a private copy. |
| R3-F4 | Closed | Existing optimized caches and complete payload consumption covered. |
| R3-F5 | Closed | Non-contention errors propagate immediately. |
| R4-F1 | Closed by scope | Semantic equivalence explicitly excluded. |
| R4-F2 | Closed | Exact source and bytecode pins verified. |
| R4-F3 | Closed | Scope and twin descriptions synchronized. |
| R5-F1 | Closed | Same-tree probe refusal independent of freshness. |
| R5-F2 | Closed | Validation and optimized-cache claims corrected. |
| **R6-F1** | **Closed** | Relative prefixes rejected before lock acquisition or preparation writes. |

## 3. Technical assessment

### Cache-path coverage

I independently compared `cache_targets()` and `existing_optimized_caches()` with the actual probe path-generation functions across all 365 tracked sources under CPython 3.14.7.

| Configuration | Result |
|---|---|
| Default cache location | 365 matched |
| Absolute redirected prefix | 365 matched |
| Absolute prefix containing `..` | 365 matched |
| Relative prefix containing `..` | Refused |
| Windows drive-relative prefix | Refused |
| Windows root-relative prefix | Refused |

The R6 fix at `tests/support/pyc_precompile.py:111–113` addresses working-directory changes, nested startup directories and ordinary subprocess inheritance through startup rejection.

Local targets cover `-I` and `-E` children. Existing optimized targets are handled separately. Arbitrary externally modified `__spec__.cached` values remain outside ordinary importer enumeration.

### Importer equivalence

**`is_fresh()` is deliberately stricter than CPython's timestamp-cache acceptance condition.** This is appropriate for the documented guarantee.

I independently exercised the real CPython 3.14.7 `SourceFileLoader.get_code()` with synthetic cache data and intercepted writes.

| Cache condition | `is_fresh` | Importer rewrites |
|---|---|---|
| Valid timestamp, flags 0 | Accept | No |
| Valid timestamp, flags 2 | Reject | No |
| Valid code with trailing bytes | Reject | No |

The additional restrictions cause conservative preparation before snapshot capture. I found no ordinary timestamp cache accepted by the helper that would subsequently trigger an importer rewrite.

Python 3.11 runtime behavior remains independently unverified this round.

### Lock correctness

| Check | Assessment |
|---|---|
| Windows byte-zero nonblocking lock | Correct |
| POSIX exclusive nonblocking `flock` | Correct |
| Shared identity independent of temporary directories | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition deadline | Approximately 120 seconds |
| Permanent non-contention errors | Propagate immediately |
| Process termination | OS releases the lock |
| Compilation duration | Outside the acquisition deadline |

No additional lock finding. Native contention and termination experiments were outside this read-only review.

### Regression tests and twins

The regression tests now provide meaningful causal evidence.

| Mutation or precondition | Assessment |
|---|---|
| Empty source inventory | Rejected |
| Missing required cache | Rejected |
| Empty pin map | Rejected |
| No-op repair | Rejected |
| CLI already loaded | Rejected |
| Missing CLI source or bytecode pin | Rejected |
| Incorrect pin digest | Rejected |
| Changed positive cache | Rejected |
| Wrong negative exception category | Rejected |
| Early probe import with fresh caches | Rejected |
| Relative cache prefix | Rejected |
| Absolute prefix | Passes prefix validation and reaches the expected import-order refusal |

The selected late modules remain suitable. The copied-tree test preserves source timestamps through `copytree`'s default `copy2` behavior on ordinary filesystems. Explicit absence, freshness, unchanged-digest and pin assertions prevent trivial positive results.

The Round 7 regression also checks that the absolute-prefix path is never created after the subsequent refusal.

## 4. Gate time budget

**The 300-second partition budget remains an acceptance risk.**

Round 7 introduces negligible additional normal-path work. The cumulative remediation still includes serialized startup scans, duplicate preparation through conftest and `pyc_ready`, copied-tree execution and potentially substantial lock waiting.

The fix note's standalone host-profile measurements of 126 and 164 seconds do not establish full-partition acceptance.

I would retain the implementation and require fresh partition receipts before declaring the gate closed.

## 5. Independent verification

| Check | Result |
|---|---|
| Branch and HEAD | `sp4_review_promotion`, `34497ff9` |
| Whole change and latest diff | Reviewed |
| Eleven review lenses | Applied |
| Production probe unchanged | Confirmed |
| Cache-path comparison | **PASS — 365 sources** |
| Relative-prefix rejection | **PASS** |
| CPython 3.14 importer experiment | **PASS** |
| Ruff, four changed Python files | **PASS** |
| Mypy, Windows target | **PASS** |
| Mypy, Linux target | **PASS** |
| Mypy, macOS target | **PASS** |
| `git diff --check` | **PASS** |
| Python 3.11 runtime | Unverified |
| Native Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. The Graphify launcher failed, so I consulted its existing graph JSON to locate the relevant probe functions.

**Final recommendation — Approve the code remediation. Proceed to the full partition gate for acceptance evidence.**