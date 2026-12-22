## P1 — Receipt integrity and ownership

### 1. An inconclusive post-error inspection still loses the publication claim

**`scripts/probe_o9_hosts.py:629–640, 2991–2995`**  
**Lens 1 — Crash between two durable steps**

**Invariant.** An ambiguous publication outcome must retain sufficient ownership evidence until the filesystem state can be positively reconciled.

**Failure scenario.** `os.replace()` completes and raises `InterruptedError`. The immediate destination inspection encounters a transient sharing violation and returns `("unsafe", None)`. The exception handler restores the previous ledger entries.

By the time rollback inspects the destination, the violation has cleared. The published receipt is valid, but its ownership entry is gone. For an originally absent destination, rollback skips it.

I reproduced this with the HEAD implementation and an in-memory pin. The subsequent inspection returned the published physical identity while the ledger contained no claim.

This leaves **SW9-R2-3 partially open** and can also defeat the staging cleanup added for SW9-R2-4.

**Adjacent variants.** Retryable errors after publication, transient parent-pin verification failures, existing destinations, previous ledger entries, interrupted rollback writes and second-target staging failures.

### 2. Two payload hashes remain between the final destination check and replacement

**`scripts/probe_o9_hosts.py:617–626`**  
**Lens 9 — The world outside the daemon**

**Invariant.** Payload-dependent preparatory work must finish before the final destination authorization check.

**Failure scenario.** A guarded batch write verifies its destination, then computes `digest_bytes(payload)` twice while populating the ledger. A concurrent writer changes the destination during either calculation. The subsequent replacement overwrites that change.

I instrumented the HEAD implementation in memory and observed this sequence:

```text
inspect destination
inspect temporary file
inspect destination
hash payload
hash payload
replace
```

The duplicate calculation occurs even when `out_path` and `dest_path` are equal. Both hashes can be computed once before the final checks.

This is an avoidable extension of the publication window. The fix note's characterization of the remaining window as exclusively an inherent syscall gap is therefore incomplete.

**Adjacent variants.** Large receipts, rollback payloads, staged receipts, identical ledger keys, distinct resolved-path aliases and destination changes during digest computation.

## P2 — Cleanup and resource lifecycle

### 3. Failed temporary-file deletion becomes silent when inspection is inconclusive

**`scripts/probe_o9_hosts.py:647–653`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** An unsuccessful cleanup must distinguish confirmed absence or foreign ownership from an unresolved cleanup outcome.

**Failure scenario.** A Windows sharing violation prevents temporary-file deletion. The same violation prevents the subsequent identity inspection, which returns `("unsafe", None)`. The owned temporary file remains, but no exception note is attached.

I reproduced the missing diagnostic using the HEAD implementation with a simulated failed deletion and unsafe inspection.

The new condition correctly suppresses false leftover claims for confirmed missing or foreign files. It also suppresses genuine unresolved cleanup failures. A separate diagnostic indicating that cleanup could not be verified would preserve accuracy.

**Adjacent variants.** Permission-denied parents, transient antivirus locks, invalidated parent pins, interrupted retry sleeps, rollback cleanup and multiple simultaneous cleanup failures.

### 4. Pending root ownership remains pathname-based

**`tests/support/sp4_promotion_fixtures.py:175–187, 772–784`**  
**Lens 6 — Authority, identity and scope**

**Invariant.** Recursive deletion must remain authorized for the physical directory originally owned by the cleanup operation.

**Failure scenario.** A store closes its runtime, but root removal fails. The store retains `_owns_root = True` and is registered in `_PENDING_ROOT_OWNERS`. Another operation removes the original directory and recreates the pathname with unrelated contents.

Either a subsequent `close()` or the per-test cleanup sweep recursively deletes the replacement directory.

I confirmed in memory that both retry paths invoke `rmtree()` again without checking physical identity.

The new ownership flag correctly handles recreation **after successful cleanup**. It does not handle replacement while cleanup is pending, an adjacent variant explicitly identified in round 2.

**Adjacent variants.** Renamed pending roots, recreated directories containing unrelated files, retained module stores, cloned stores, cleanup through the global sweep and replacement between partial deletion attempts.

## Round-2 closure assessment

| Finding | Status | Assessment |
|---|---|---|
| SW9-R2-1 | Closed | Initial unsafe destinations are refused. Subsequent identity changes fail validation. |
| SW9-R2-2 | Partial | Temporary-file reads and backup closure now precede destination validation. Finding 2 remains. |
| SW9-R2-3 | Partial | Confirmed publication retains its claim. Inconclusive inspection still loses it. |
| SW9-R2-4 | Partial | The staging `finally` correctly records available claims, and cleanup reports failure. Finding 1 can still remove the necessary claim. |
| SW9-R2-5 | Partial | Exception-note conversion and rollback aggregation are correct. Finding 3 remains. |
| SW9-R2-6 | Closed | `lstat()` distinguishes descendant disappearance from confirmed root absence and propagates inaccessible-root errors. |
| SW9-R2-7 | Partial | Successful cleanup relinquishes ownership. Pending-root replacement remains exposed. |
| SW9-R2-8 | Closed | The extended mixed-file oracle detects omitted serial accounting. |

## Residual rename limitation

I accept the inherent final check-to-rename race under the stated owner-only, trusted-same-user model. Portable `os.replace()` provides no expected-identity compare-and-swap operation for an existing destination.

**I do not require `os.link()` publication for absent destinations** under that model.

However, the two payload hashes identified in finding 2 are avoidable preparatory work. Moving them ahead of final validation would make the residual-limit argument substantially more accurate.

## Round-2 regression tests

| Test | Against round-1 code |
|---|---|
| Unsafe destination state | Fails as intended |
| Destination appearing during temporary-file read | Fails as intended |
| Replacement raising after publication | Fails as intended |
| Probe failure after staged publication | Fails as intended |
| Temporary-file note accuracy and conversion | Fails as intended |
| Rollback exception-note preservation | Fails as intended |
| Descendant disappearance during removal | Fails as intended |
| Repeated close after successful removal | Fails as intended |
| Extended mixed-file serial-tail oracle | **Passes**, as expected for an oracle-strength improvement |

I executed the extended serial-tail test against the round-1 partitioning implementation in memory. It passed and detected both omitted mixed-file serial accounting and ignored accumulated serial sums. The existing single-shard assertion also detected unconditional serial splitting.

The other eight assessments are based on source inspection. I did not execute filesystem integration tests because the review requires no file modifications.

## Original scope and verification

- Confirmed branch `sp4_review_promotion` and HEAD `3c0c32733098c63e79867faf2878d4f638f32064`.
- Reviewed the round-2 fix independently of the graph rebuild.
- Found no additional issue in the examined original swarm scope or round-1 fixes beyond the four findings above.
- Graphify's launcher failed. I consulted the existing graph data directly and inspected the committed changes.
- Native Windows filesystem behavior, POSIX integration and full-suite timing remain independently unverified.
- No files modified.

VERDICT: CHANGES REQUESTED