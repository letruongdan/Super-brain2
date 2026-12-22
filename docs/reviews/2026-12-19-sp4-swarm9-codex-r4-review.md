## P2 — Cleanup ownership

### 1. Reused directory identities can authorize deletion of a replacement root

**`tests/support/sp4_promotion_fixtures.py:156–159, 170–182`**  
**Lens 6 — Authority, identity and scope**

**Invariant.** Recursive deletion must remain authorized for the original physical directory throughout its ownership lifetime.

**Failure scenario.** A store closes its runtime, but directory removal fails. Another operation deletes the directory and recreates it at the same pathname. A POSIX filesystem can reuse the original inode number. The replacement consequently has the same `(st_dev, st_ino)` tuple, and `_remove_tree()` recursively deletes unrelated contents.

I reproduced the decision in memory by supplying the same device and inode for two successive directory generations. HEAD called `rmtree()`.

The new regression test also assumes that removing and recreating a directory necessarily produces a different identity. That assumption makes the test filesystem-dependent.

**Adjacent variants.** Immediate inode reuse, zero or unreliable inode values, retained module stores, cloned stores, partial deletion followed by recreation, and both cleanup retry paths.

### 2. Template handoff discards physical ownership before recursive deletion

**`tests/support/sp4_promotion_fixtures.py:238–242, 2556–2563`**  
**Lens 4 — Every path to the same invariant**

**Invariant.** Transferring cleanup responsibility must preserve the evidence required to authorize eventual deletion.

**Failure scenario.** A seed store becomes a cached template. The handoff removes its entry from `_CREATED_DIR_IDS`. Another operation renames the template directory and creates an unrelated directory at the original pathname. At interpreter exit, `_cleanup_runtime_stores()` calls `shutil.rmtree()` on the replacement without checking identity.

I confirmed in memory that HEAD invokes `rmtree()` even when the replacement has a different inode.

Best-effort exit cleanup can reasonably tolerate an unsuccessful deletion. It still needs to establish ownership before deleting anything.

**Adjacent variants.** Replacement before template reuse, cache invalidation, failed template initialization, renamed template roots, inaccessible directories and repeated exit cleanup.

## P3 — Regression-test quality

### 3. The hash-count oracle does not establish ordering

**`tests/integration/test_sp4_review_host_profile.py:15005–15028`**  
**Lens 10 — Evidence and oracles**

**Invariant.** A regression test must distinguish the required operation ordering from an implementation that violates it.

**Failure scenario.** Move the single `payload_sha = digest_bytes(payload)` calculation immediately after the final destination check and before ledger assignment. The test still passes because it asserts only that hashing occurred once.

I applied this mutation exclusively in memory and observed the following sequence.

```text
inspect destination
inspect temporary file
inspect destination
hash payload
replace
```

The mutation restores the avoidable publication window identified in SW9-R3-2 while satisfying the new assertion.

**Adjacent variants.** Hashing once per retry, distinct ledger aliases, guarded writes, rollback payloads and mutation of the destination during hashing.

## Round-3 closure assessment

| Finding | Status | Assessment |
|---|---|---|
| SW9-R3-1 | Closed | An unsafe post-error inspection retains the claim and propagates without retry. Confirmed foreign or missing destinations restore previous ledger entries. |
| SW9-R3-2 | Implementation closed | Hashing precedes the attempt loop. The regression oracle remains incomplete under finding 3. |
| SW9-R3-3 | Closed | Cleanup distinguishes owned, missing, foreign and unverifiable temporary files. |
| SW9-R3-4 | Partial | Different physical identities are refused correctly. Identity reuse and template handoff remain exposed. |

## Round-3 tests against round-2 code

| Regression test | Against round 2 |
|---|---|
| `test_swarm9_r3_inconclusive_look_after_replace_error_keeps_claim` | Fails because the claim is discarded. |
| `test_swarm9_r3_payload_hashed_once_before_destination_checks` | Fails because hashing occurs twice. |
| `test_swarm9_r3_unverifiable_temp_cleanup_is_reported` | Fails because the diagnostic is absent. |
| `test_swarm9_r3_cleanup_never_deletes_a_replaced_root` | Fails because cleanup deletes the replacement without raising. |

All four have valid RED conditions against round 2. The third-round hash test nevertheless misses the ordering mutation described above.

## Earlier rounds and original scope

I found no additional issue in the examined receipt retry classification, rollback diagnostics, staging reconciliation, shard validation, serial-tail accounting, M2 changes or module-fixture lifecycle beyond the findings above.

SW9-R2-7 and SW9-R3-4 remain partially open through the directory-ownership findings. I cannot confirm unconditional closure of rounds 1–2 and the original scope.

**Verification limits.** Confirmed branch `sp4_review_promotion`, HEAD `9c3d5f1b`, and fix commit `babf3f3d`. Compared committed implementations and exercised the relevant functions with isolated in-memory Python doubles. Graphify's launcher failed, and automatic approval review rejected the escalation request. I inspected the checked-in graph directly. Full pytest, native Windows filesystem behavior, POSIX integration and hosted CI remain independently unverified. No files were modified.

VERDICT: CHANGES REQUESTED