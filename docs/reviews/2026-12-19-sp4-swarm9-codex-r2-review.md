## P1 — Receipt integrity and ownership

### 1. An unsafe destination can pass the new state comparison

**`scripts/probe_o9_hosts.py:592–601`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** Replacement requires a positively established destination identity or confirmed absence.

**Failure scenario.** `inspect_regular_child_identity()` returns `("unsafe", None)` both when capturing `dest_before` and immediately before replacement. The tuples compare equal, so an unguarded write proceeds.

On POSIX, a FIFO is a concrete example. The inspection rejects it as non-regular, but `os.replace()` can replace it with a regular file. On Windows, repeated identity-inspection failures can likewise satisfy the comparison.

I reproduced acceptance of the unsafe state using the HEAD implementation with an in-memory pin.

**Adjacent variants.** Unreadable regular files, invalid physical IDs, different unsafe objects between attempts, staging writes and guard-path mismatches.

### 2. An unguarded destination can change during the new temporary-file read

**`scripts/probe_o9_hosts.py:598–607, 619`**  
**Lens 9 — The world outside the daemon**

**Invariant.** Destination authorization must remain valid through the last preparatory operation preceding publication.

**Failure scenario.** An initially absent destination passes the state comparison. While `read_regular_child_verified()` reads the temporary payload, another writer creates the destination. The subsequent `_verify_expected_target_under_pin()` returns immediately because no guard is installed. Replacement overwrites the foreign file.

The new bounded read introduces an additional filesystem operation between destination validation and replacement. I reproduced this ordering with an in-memory pin.

Guarded batch writes receive another destination check. Direct writes and staging remain exposed.

**Adjacent variants.** Existing destinations replaced during the read, same-identity content edits during retry, large payloads, and destination changes during backup-handle closure.

### 3. A successful replacement followed by an `OSError` loses its ownership claim

**`scripts/probe_o9_hosts.py:618–631, 2972–2976`**  
**Lens 1 — Crash between two durable steps**

**Invariant.** An ambiguous publication outcome must retain sufficient identity evidence to reconcile the actual filesystem state.

**Failure scenario.** A replacement completes, but an `OSError`-derived interruption reaches the caller before `replaced = True`. The exception handler unconditionally restores the old ledger entries.

For an originally missing second target, rollback sees an existing receipt without a written entry and skips it. The first target rolls back successfully, leaving a partially published batch.

I reproduced the lost ledger entry by making the replacement stand-in complete publication and then raise `InterruptedError`. A `KeyboardInterrupt` preserved the claim, confirming the distinction between the exception paths.

The identity-based rollback rule is sound once the ledger is accurate. Removing `fallback_new_sha` correctly prevents the original foreign-file deletion.

**Adjacent variants.** Originally existing targets, ambiguous network-filesystem rename failures, retryable exceptions after publication, interrupted rollback writes, and preservation of previous ledger entries.

## P2 — Cleanup and resource lifecycle

### 4. Failed post-publication verification can leave an untracked staging receipt

**`scripts/probe_o9_hosts.py:632–636, 2813–2827, 3021–3022`**  
**Lens 4 — Every path to the same invariant**

**Invariant.** Every successfully created owned staging artifact must remain discoverable by cleanup even when verification fails.

**Failure scenario.** A real probe publishes its staging receipt successfully. The new post-replace read then fails because of a transient sharing violation or an in-place edit.

The staging ledger contains the physical identity, but execution never reaches `stage_tree.record_verified_child_file_id()`. The `finally` block resets the ledger context, and `stage_tree.cleanup()` refuses to delete the unrecorded file.

`_ProbeTempTree.cleanup()` also discards the cleanup result. The staging receipt and directory can remain without a cleanup diagnostic.

The new batch regression test uses a stub that bypasses staging publication entirely.

**Adjacent variants.** Failure on the second staged target, interruption immediately after staging replacement, probe teardown failure after successful persistence, and foreign replacement of a staged receipt.

### 5. Rollback discards temporary-file cleanup notes

**`scripts/probe_o9_hosts.py:636–638, 2993–2997`**  
**Lens 8 — What actually left, and to whom**

**Invariant.** Cleanup diagnostics must survive exception translation and aggregation.

**Failure scenario.** Restoring the first receipt during rollback fails, and deleting the rollback temporary file also fails. `_atomic_write_bytes()` attaches the expected exception note.

The rollback handler retains only `str(rb_exc)`. Python exception notes are excluded from that string. The final `RuntimeError` chains from `write_exc`, so the rollback exception and its note are lost.

There is also a diagnostic false positive. `delete_regular_child()` returns `False` for an already missing file or a foreign replacement when an expected physical identity is supplied. The new note consequently claims a staged file was left behind even when the owned file no longer exists.

**Adjacent variants.** Wrapped `BrainError`, externally removed temporary files, foreign temporary-file replacements, interrupted sleep, and multiple rollback cleanup failures.

### 6. `_remove_tree()` suppresses descendant disappearance as root disappearance

**`tests/support/sp4_promotion_fixtures.py:150–153, 171–178, 759–766`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** Cleanup tracking may be released only after successful deletion or confirmed absence of the tracked root.

**Failure scenario.** On supported Python 3.11 or 3.12, a descendant disappears while `shutil.rmtree()` traverses the directory. The operation raises `FileNotFoundError` before completing removal of the root.

`_remove_tree()` suppresses that exception indiscriminately. Both callers subsequently remove the root from tracking even though the directory can remain.

Python 3.13 and later ignore descendant `FileNotFoundError` internally, so the reported Python 3.14 verification does not exercise this compatibility case. The repository declares Python `>=3.11`.

**Adjacent variants.** Partial recursive deletion, disappearance of a nested directory, genuinely missing roots, permission-denied parents, and repeated module-store cleanup.

### 7. Repeated `close()` can delete a newly recreated directory

**`tests/support/sp4_promotion_fixtures.py:751–766`**  
**Lens 6 — Authority, identity and scope**

**Invariant.** A completed cleanup must relinquish authority over the former resource location.

**Failure scenario.** A store closes successfully and its root is removed. Another operation subsequently recreates that pathname. A second `close()` skips runtime closure because `_closed` is true, but still invokes `_remove_tree(self.root_dir)` unconditionally.

The newly created directory is recursively deleted despite the original cleanup having completed and released its tracking.

The retry requirement for failed removal is legitimate. The implementation does not distinguish pending removal from completed removal.

**Adjacent variants.** Repeated successful close, retry following failed removal, replacement of a pending root, retained module stores, and closed template stores.

## P3 — Test quality

### 8. The serial-tail oracle still misses mixed files on the multi-shard path

**`tests/architecture/test_sp4_remed_e_gate_f19.py:285–306`**  
**Lens 10 — Evidence and oracles**

**Invariant.** The scheduling oracle must detect omitted serial accounting for files containing both parallel and serial tests.

**Failure scenario.** I evaluated the following behavioral mutation in memory:

```python
ser_cost = (
    0 if par_counts[file]
    else _estimated_serial_cost_ms(file, ser_counts[file])
)
```

The new test's expected placement and both embedded mutation comparisons still pass. Its serial cases belong exclusively to serial-only files.

Adding `test_sp2_5_production_wiring.py::test_par` to the inventory exposes the difference. The original implementation keeps both serial-bearing files together, while the mutant separates them.

The existing `m4a` mixed-file assertion exercises `shards=1`, where serial splitting is deliberately disabled.

**Adjacent variants.** Mixed files with multiple serial cases, mixed wheel fixtures, ignored accumulated serial sums, zeroed serial weights and unconditional splitting.

## Round-one closure assessment

| Finding | Status | Assessment |
|---|---|---|
| SW9-1 | Closed | Bounded pre-replace reads and post-replace verification detect changed payloads. Finding 4 covers the new staging failure path. |
| SW9-2 | Partial | Ordinary appearance and physical replacement are detected between attempts. Findings 1–2 remain. |
| SW9-3 | Partial | Content-only ownership fallback is removed. Finding 3 remains. |
| SW9-4 | Partial | Failed module-root removal is re-tracked. Findings 6–7 remain. |
| SW9-5 | Partial | Access-denied handling is improved. Finding 6 remains on older supported Python versions. |
| SW9-6 | Partial | Direct exceptions receive notes. Finding 5 remains. |
| SW9-7 | Partial | Both advertised mutants are detected. Finding 8 remains. |
| SW9-8 | Closed | Both entry points reject invalid shard counts and preserve the `run_gate(None)` default. |
| SW9-9 | Closed | `failed_roots` prevents duplicate processing within the same cleanup pass. |

## Regression-test assessment

| New test or assertion | Against round-one code |
|---|---|
| Changed temporary bytes | Fails as intended |
| Changed published bytes | Fails as intended |
| Appeared or replaced destination, both parameter values | Fails as intended |
| Foreign receipt containing intended bytes | Fails as intended |
| Temporary-file deletion diagnostic | Fails as intended |
| Failed module-root tracking | Fails as intended |
| Single locked-root diagnostic | Fails as intended |
| Inaccessible-root cleanup | Fails as intended |
| Extended bad-shard loop | Fails on `1.5` |
| Serial-tail accounting oracle | **Passes against round one**, as expected for an oracle-strength improvement |

I independently executed the partitioning logic from `d8523686` and `b344c553` in memory. The new serial-tail oracle produced identical expected assignments on both revisions and detected disabled splitting, zeroed serial weights and ignored serial sums. The mixed-file mutation survived.

The shard validator rejected booleans, fractions, integral floats, strings, infinity and NaN at HEAD. The extended bad-shard loop directly exercises `partition_files` only.

## Other verification

- Confirmed branch `sp4_review_promotion` and HEAD `b344c55368ae9b9692b83aa7b6c254e3ede8b162`.
- Reviewed the requested committed changes independently of working-tree changes.
- Found no additional issue in the remaining original nine-file scope beyond the findings above.
- Ordinary two-target publication, backup-handle closure, reverse-order rollback and the unchanged M2 annotations remain consistent under source inspection.
- Graphify failed to launch, and its escalation request failed. The available Python interpreter lacked pytest. Host and fixture regression assessments therefore rely on source inspection and isolated simulations. Full pytest, native Windows integration, POSIX execution and hosted timing remain independently unverified.
- No files modified.

VERDICT: CHANGES REQUESTED