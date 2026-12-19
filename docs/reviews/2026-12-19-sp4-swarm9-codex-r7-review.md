## P3 — Regression-test evidence

### 1. The refused-clone test does not verify lease release or root removal

**Location** — `tests/integration/test_sp4_remed_c_promotion.py:1545–1554`, `docs/reviews/2026-12-19-sp4-swarm9-fix-note.md:693–699`

**Invariant.** A failed operation must release its acquired resources, and its regression test must independently verify those releases.

**Lens 10 — Evidence and oracles**

**Failure scenario.** Remove `lease.release()` at `tests/support/sp4_promotion_fixtures.py:778`. The refused clone never enters `_OPEN_STORES`, so the existing assertion still passes. POSIX permits removing an open lock file, and the subsequent rebuild uses a different root. Neither operation proves that the original lease was released.

Similarly, the test calls `cleanup_runtime_promotion_stores()` without asserting that the refused clone's directory disappeared. The fix note claims this outcome is verified.

I independently exercised the committed test and extracted clone failure path using in-memory doubles.

| Mutation | Result |
|---|---|
| Unmodified failure path | Passed |
| Remove post-copy identity guard | Failed as required |
| Remove cache-lookup identity guard | Failed as required |
| Remove lease release | **Passed with lease held** |
| Disable root cleanup | **Passed with root remaining** |

**Adjacent variants.** Capture the actual acquired `WriterLease` and refused clone root. Assert `not lease.held`, no open handles, physical root absence after cleanup, and removal from tracking registries. Exercise persistent replacement during database copying and CAS copying. Independently mutate lease release and root removal.

## SW9-R6-1 closure assessment

| Requirement | Assessment |
|---|---|
| Replacement during copying | Closed for the shared post-copy guard |
| Clone refusal | Closed |
| Independent detection of both identity guards | Closed |
| Exact cache entry | Closed |
| Subsequent successful rebuild | Closed |
| Lease release implementation | Correct on the examined failure path |
| Lease and root cleanup evidence | Open — finding 1 |

The new test establishes its own cache entry and tolerates unrelated cached datasets. I found no additional order-dependent failure. Its `finally` block removes the replacement and stash directories. The superseded template's identity bookkeeping remains until exit cleanup, consistent with the existing template lifecycle.

## Whole-scope assessment

I found no additional P1/P2/P3 in the nine files identified by the fix note or the subsequent swarm-9 fixes, within the round-3 and round-6 accepted limits. The remaining finding concerns regression evidence, without expanding the accepted threat model.

**Verification limits.** Reviewed branch `sp4_review_promotion`, HEAD `38895112`, fix `f1a4ae63`. The mutation results above use isolated in-memory doubles. Full pytest, native POSIX execution and hosted CI were not independently verified. No files were modified.

VERDICT: CHANGES REQUESTED