## P1 — Receipt integrity and ownership

### 1. Retry can publish modified temporary-file contents

**`scripts/probe_o9_hosts.py:593–620`**  
**Lens 9 — The world outside the daemon**

**Invariant.** The bytes published by an atomic write must match the intended payload, including after an interrupted attempt.

**Failure scenario.** The first `os.replace` fails with WinError 32. During the retry delay, another process modifies the temporary file in place without changing its physical identity. The identity check passes, and the next attempt publishes the modified bytes. The ledger records `digest_bytes(payload)` despite the different contents actually published.

The post-replace check at lines 2920–2925 verifies physical identity only, so the batch can report success.

**Adjacent variants.** Same-length edits, truncation, modification during rollback, and an in-place edit after the final identity check.

### 2. Unguarded retries can overwrite a newly appeared destination

**`scripts/probe_o9_hosts.py:541–547, 591–605`**  
**Lens 6 — Authority, identity and scope**

**Invariant.** A retry must preserve the original destination identity or its original absence.

**Failure scenario.** A direct `_atomic_write_bytes` call encounters WinError 32. During the delay, another process creates a regular destination file or replaces the existing one. Without `_EXPECTED_TARGET_GUARD`, `_verify_expected_target_under_pin` returns immediately. The next attempt overwrites the foreign file.

The final batch publication and rollback install guards. The staging path at lines 2792–2805 and direct probe calls do not.

**Adjacent variants.** Initially missing destinations, replacement with identical bytes, existing-file in-place edits, and guard-path mismatches.

### 3. Rollback can delete a foreign file after a correctly refused retry

**`scripts/probe_o9_hosts.py:2912–2917, 2955–2974`**  
**Lens 1 — Crash between two durable steps**

**Invariant.** Rollback must establish ownership through physical identity before deleting or replacing a file.

**Failure scenario.** A destination was initially absent. The first replace fails, and another writer creates a file containing the intended receipt bytes during the delay. The retry correctly refuses the appeared destination. However, `persisted_history` already contains the entry, and the batch ledger has no successful write record. Rollback accepts `fallback_new_sha` as evidence of ownership and deletes the foreign file.

This fallback predates the reviewed change, but the new retry window provides a concrete path into it. The retry guard therefore does not preserve ownership end to end.

**Adjacent variants.** Originally existing destinations, identical-content concurrent writers, interruption immediately after successful replacement, and rollback of earlier batch entries.

## P2 — Cleanup and resource lifecycle

### 4. Failed module-store directory removal loses cleanup tracking

**`tests/support/sp4_promotion_fixtures.py:735–755`**  
**Lens 5 — Concurrency, shutdown and cutoffs**

**Invariant.** A resource must remain tracked until its cleanup succeeds or its absence is established.

**Failure scenario.** `retain_across_tests()` removes the root from `_CREATED_DIRS`. At module teardown, `close()` successfully closes the runtime and removes the store from `_MODULE_STORES`. Windows then raises `PermissionError` during `rmtree`.

The teardown reports the error, but neither registry retains the root. The exit cleanup cannot retry it.

**Adjacent variants.** Transient antivirus locks, partial directory deletion, failed module setup after retention, and repeated `close()` calls.

### 5. Directory existence checks can silently discard inaccessible roots

**`tests/support/sp4_promotion_fixtures.py:162–169, 752–755`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** An inaccessible resource must not be classified as successfully removed.

**Failure scenario.** On Python 3.14, `Path.exists()` can return `False` for an OS-level access error. Both cleanup paths then skip `rmtree` and remove the directory from tracking. Cleanup reports success while the directory remains.

This contradicts the stated requirement to surface every cleanup failure.

**Adjacent variants.** Permission-denied parents, broken links, transient filesystem errors, and genuinely missing roots.

### 6. Failed temporary-file deletion is silently ignored

**`scripts/probe_o9_hosts.py:612–615`**  
**Lens 4 — Every path to the same invariant**

**Invariant.** Failed publication must account for every owned temporary file left behind.

**Failure scenario.** A sharing violation persists through all six attempts. The same lock prevents `delete_regular_child()` from obtaining deletion access. That method returns `False`, which the exception handler ignores. The original exception propagates, but the temporary file remains without a reported cleanup failure or retry record.

This cleanup weakness existed before the retry change and remains relevant to the new exhaustion path.

**Adjacent variants.** Non-retryable errors, interrupted sleep, foreign temporary-file replacement, and deletion failure during rollback.

## P3 — Validation and test quality

### 7. Serial-tail balancing can be removed without defeating the new partition assertions

**`tests/architecture/test_sp4_remed_e_gate_f19.py:127–141, 172–185, 261–281`**  
**Lens 10 — Evidence and oracles**

**Invariant.** A behavioral oracle must distinguish the intended scheduling behavior from an implementation that omits it.

**Failure scenario.** The two `::test_serial_case` identifiers do not match `SERIAL_NODE_PREFIXES`. The purported mixed inventory has no serial nodes.

I also evaluated an in-memory mutation that disables serial splitting altogether. The `shards=1` and `shards=8` assignments still differ, satisfying the principal comparison. The final `m4a` assertion checks the single-shard bypass and cannot detect omission of serial accounting on the multi-shard path.

The CPU-independence test passed against `2609932c`, failed against intermediate commit `99f4f095`, and passed against HEAD. It is a valid regression oracle for that intermediate defect.

**Adjacent variants.** Zeroed serial weights, ignored serial sums, unconditional serial splitting, and real serial prefixes with both parallel and serial cases in one file.

### 8. Positive non-integer shard counts bypass validation

**`scripts/gate.py:705–706, 1443–1444`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** A shard count must be a positive integer at every public entry point.

**Failure scenario.** `partition_files(..., shards=1.5)` returns a partition successfully. The corresponding execution path can subsequently fail when `shard_files()` passes a fractional size to `range()`.

I verified that booleans, zero and negative integers are rejected. The CLI integer parser also prevents fractional input.

**Adjacent variants.** Floating-point integral values, infinity, NaN, strings, and consistency between partitioning and execution validation.

### 9. A single directory failure can be reported twice

**`tests/support/sp4_promotion_fixtures.py:153–175, 748–755`**  
**Lens 10 — Evidence and oracles**

**Invariant.** Cleanup diagnostics must accurately identify distinct failed resources.

**Failure scenario.** A per-test store closes successfully, leaves `_OPEN_STORES`, and fails its first `rmtree`. The directory loop immediately retries the same root. A persistent lock produces two errors for one resource, reported as two failed items.

The author's observation is correct. This is primarily a diagnostic defect.

**Adjacent variants.** A successful immediate retry, two independently locked stores, and combined runtime-close and directory failures.

## Other verification results

- **Scope:** Confirmed branch `sp4_review_promotion`, HEAD `d8523686`, all 14 commits, and unchanged contents of the nine target files since `83398d6a`.
- **Partition coverage:** In-memory checks passed for empty inputs, repeated files, reversed inventories, partition counts 1–4, 6, 9 and 17, and shard counts 1, 2, 4 and 8. No duplicate or omitted files were observed.
- **Timing:** The six-partition, four-shard model produced estimated peak pytest durations of approximately 231–240 seconds, including serial tails. With two execution shards, estimates rose to 354–462 seconds. These are scheduling estimates using Windows weights, not measured CI durations. The 300-second enforcement and receipt timing contract remain unchanged. Hosted budget compliance is unverified.
- **Windows pinning:** Dropping `allow_owner_delete=True` is sound for the inspected paths. Child deletion obtains separate deletion access, and empty output-directory reclamation uses a separate owner-delete pin.
- **Retry classification:** Non-retryable errors propagate. Retrying WinError 5 introduces bounded latency without suppressing the final failure.
- **Module fixture:** Normal successful teardown closes the retained store once. Cached templates remain outside per-test cleanup. The module deletion failure path is covered by finding 4.
- **M2:** The annotations introduce no runtime behavior change. The Windows-only observer skip is justified, and the narrowed exception and CLI assertions improve specificity.

**Review limitations:** The graphify launcher could not resolve its installation, and escalation was rejected. The project virtual environment was also inaccessible. I used repository diffs, source inspection and isolated in-memory Python checks. I did not run the full pytest suite or hosted CI. No files were modified or resealed.

VERDICT: CHANGES REQUESTED