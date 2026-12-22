# Round 3 independent review

**Branch** `sp4_review_promotion`  
**Reviewed HEAD** `cfc62ddc8d5f697bf4f40ae51824b78ca9da46cf`  
**Full range** `83398d6a..HEAD`  
**Priority range** `6e42c002..HEAD`

The redesign eliminates the original stage-directory cleanup failure modes. Both round-2 P2 findings are closed. The Windows concurrency fix protects the current daemon materialization path, but the store still exposes operations that bypass that protection.

I found **two P3 findings**, with no demonstrated P1 or P2 failure in the current daemon execution path.

## Findings

### CX4-1 — P3 — Direct verification and sweep bypass the store lock

**Location** `src/superbrain/adapters/harness/_o9_config_store.py:58–68,168–200,203–210`

**Lens 4 — Every path to the same invariant**  
**Related lens 5 — Concurrency, shutdown and cutoffs**

**Invariant** — Every supported store operation must respect publication serialization and the protection of digests already requested by this process.

The amendment specifies that `ensure`, `verify` and sweep execute under a single module lock. The implementation acquires `_STORE_LOCK` in `ensure_o9_config_file()` and `sweep_o9_config_dir_once()`.

Two separately callable interfaces remain unlocked.

- `verify_o9_config_file()` opens the pinned reader directly.
- `sweep_o9_config_dir()` performs deletion using only its supplied `keep_names`, independently of `_KEPT`.

Both functions are documented in the implementation plan and called directly by the tests.

**Concrete failure scenario**

1. Thread A holds `_STORE_LOCK` and publishes a hard link.
2. Thread B calls `verify_o9_config_file()` directly on the published digest.
3. B opens the Windows read handle without delete sharing.
4. A attempts to unlink its temporary name and encounters the original CX3-3 sharing conflict.

There is a second variant involving deletion.

1. A materialization registers digest A in `_KEPT` and returns its path.
2. Another caller invokes `sweep_o9_config_dir(cfg, frozenset({B}))` directly.
3. The sweep considers A stale and deletes it despite the recorded protection.

I reproduced both lock bypasses using the actual function bodies with in-memory filesystem substitutes.

```text
verified during lock True
swept during lock True protected digest removed True
finished while locked True
```

The reproduction establishes control flow and the deletion decision. It does not establish a native NTFS sharing violation.

**Severity rationale** — The current production callers use the locking wrappers. I found no production caller invoking either bypass directly. This limits the present exposure, but the documented store interface and the implementation disagree.

**Recommended correction**

Make the unlocked implementations explicitly private, lock-required helpers. Provide serialized entry points for any operations intended to remain independently callable. Ensure independently callable maintenance operations respect the accumulated keep set.

**Adjacent variants to check next round**

- Direct verification during publication.
- Direct sweep while another thread is publishing.
- Direct sweep with a disjoint keep set after successful materialization.
- Nested verification from locked ensure without introducing a non-reentrant-lock deadlock.
- Regression tests covering every intended store entry point.

### CX4-2 — P3 — The serialization test does not establish successful sweep completion

**Location** `tests/integration/test_sp4_o9_config_store.py:349–377`

**Lens 10 — Evidence and oracles**

**Invariant** — A concurrency regression must establish that each participant reached the contested operation, remained excluded during publication, and subsequently completed successfully.

The new test starts two threads from inside the patched `os.link()` and uses two timed joins followed by `is_alive()` checks.

This demonstrates that the threads have not finished within the observation interval. It does not establish that both have reached the contested store operation.

More importantly, after publication the test checks the racing ensure result but does not check the sweep result, its exception state, or whether the sweep thread terminated after its final join.

**Concrete failure scenario**

1. The sweep thread blocks correctly during publication.
2. After the publisher releases `_STORE_LOCK`, the sweep starts and encounters an exception or becomes stuck.
3. The racing ensure returns the expected path.
4. The directory contains no temporary names.
5. The test's explicit assertions can still succeed because they never require successful sweep completion.

A delayed thread can also satisfy the initial blocking assertion without having attempted lock acquisition.

**Recommended correction**

Use explicit synchronization events to establish participant entry, capture exceptions from both workers, and require successful termination and an observable sweep outcome. Retain the final no-temp assertion.

**Adjacent variants to check next round**

- Sweep raises after acquiring the lock.
- Sweep never finishes after publication.
- A worker starts late.
- Serialization is removed from only one entry point.
- The sweep executes successfully after publication and observes the valid final digest.

## Round-2 closure assessment

| Finding | Assessment | Evidence |
|---|---|---|
| CX3-1 — Out-of-range PID | **Closed** | Native calls are preceded by the `1..0x7FFFFFFF` range check. The regression exercises the actual helper. |
| CX3-2 — Metadata failure consumes latch | **Closed** | Non-not-found metadata errors propagate to the sweep, preserve the entry and prevent latch consumption. The regression demonstrates subsequent repair. |
| CX3-3 — Concurrent verification strands temp | **Closed on the daemon path, incomplete at the store interface** | Ensure and once-only sweep share the lock. Direct operations remain exposed through CX4-1. |

The PID range restriction is conservative. Even if an OS supplies an identifier outside that accepted range, the outcome is retention, which is safe for the deletion invariant.

## Round-1 closure assessment

| Finding | Assessment |
|---|---|
| CX2-1 — Unreadable digest deleted | **Closed.** Inconclusive reads preserve the file and permit retry. |
| CX2-2 — Retry deletes live same-process work | **Closed on the daemon path.** Own-PID protection and accumulated keep names cover retry. See CX4-1 for direct sweep. |
| CX2-3 — Unbounded existing-file reads | **Closed.** The store passes the configured bound to both platform readers. |
| CX2-4 — Removed receipt coverage | **Closed.** The deadline parser and receipt-verdict matrix have been restored. |
| CX2-5 — Machine-dependent PID 1 | **Closed.** The relevant test explicitly controls the liveness observation. |
| CX2-6 — Unknown process state authorizes deletion | **Closed.** Invalid identifiers, access failures and inconclusive native results preserve temps. |

## CX1 disposition

I found no recurrence of the original destructive stage-directory transitions within the declared trust boundary.

| Original finding | Disposition |
|---|---|
| CX1-1 — Lost publication identity | Publication registry removed. |
| CX1-2 — Deferred prune deletes replacement | Deferred conditional prune removed. |
| CX1-3 — Orphan publication markers | Marker lifecycle removed. |
| CX1-4 — Deletion after transient classification | Replacement sweep requires positive evidence on the production path. |
| CX1-5 — Foreign guard creation | Guard mechanism removed. |
| CX1-6 — Insufficient deferred-transition evidence | Original transition removed. The broader oracle concern remains relevant through CX4-2. |

The redesign is substantially easier to reason about than the former cleanup state machine.

## Additional review results

### Publication and launch integrity

- Exclusive temporary creation, complete writing, synchronization, close and no-overwrite publication establish the intended publication order.
- Existing targets are verified before reuse.
- A losing publisher verifies the winning target.
- A corrupt existing target is refused by ensure.
- Receipt placeholder handling and profile digest construction remain unchanged.
- I found no demonstrated wrong-byte host launch within the stated trust boundary.

### Crash windows and reclamation

| Interruption | Expected recovery |
|---|---|
| During temporary writing | Unpublished temp retained until the writer is confirmed dead. |
| After synchronization, before link | Same recovery rule. |
| After link, before temporary unlink | Complete final file and an additional temporary name. |
| During sweep | Failed inspection or intended removal leaves the latch eligible for retry. |
| After successful sweep | Subsequent requests reuse verified files without repeating normal reclamation. |

PID reuse conservatively retains residue when another live process owns the recycled identifier. Current-process PID reuse is also protected.

An unrelated temporary-unlink failure can still leave an extra name until a later process reclaims it. The fix note acknowledges this limitation.

### Removed functionality and tests

- No remaining references were found in `src`, `scripts` or `tests` to the deleted stage modules, DACL module or former PID helper.
- The removed stage tests predominantly exercise machinery that no longer exists.
- The mixed-purpose deadline verification coverage has been restored.
- The probe re-snapshot adjustment retains the missing-snapshot and stale-bytecode negative checks.
- The legacy `_o9_profile` residue and exceptional orphan-handle retention are documented limitations.

### Source line limits

All seven surviving changed source files satisfy the 600-line limit.

| Source file | Lines |
|---|---:|
| `_o9_config_store.py` | 210 |
| `_profile_config_checks.py` | 597 |
| `_receipt_verify.py` | 439 |
| `_scratch_win32.py` | 61 |
| `_o9_scratch_win32.py` | 441 |
| `host_probe.py` | 346 |
| `_daemon_handoff_factory.py` | 594 |

## Verification boundary

This was a read-only review. I inspected the requested Git ranges, supporting implementations, prior findings, design amendment, plan, fix note and test changes. I ran an in-memory concurrency probe with bytecode generation disabled.

The required Graphify query failed at its launcher. Automatic approval review rejected the retry outside the sandbox. I continued using the supplied file locations and Git history.

I did not run pytest, native NTFS sharing experiments, POSIX integration tests or the full architecture gates. No source or test files were edited. Git status showed a modified Graphify query-stamp file, which I left untouched.

I recommend resolving the two remaining interface and evidence issues before resealing.

VERDICT: CHANGES REQUESTED