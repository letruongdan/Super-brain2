## Round 5 independent review

**Branch** `sp4_review_promotion` · **HEAD** `6abea172`  
**Full range** `83398d6a..HEAD` · **Priority range** `9adfee6a..HEAD`

I found **one P3 finding**. CX5-1’s original reproduction is fixed, but the same protection invariant still fails through an alternate Windows path spelling.

No P1 or P2 defect was demonstrated in the current daemon execution path.

## Finding

### CX6-1 — P3 — Windows directory aliases bypass digest protection

**Location** [\_o9_config_store.py:177–182](src/superbrain/adapters/harness/_o9_config_store.py#L177), [216–222](src/superbrain/adapters/harness/_o9_config_store.py#L216)

**Lens 4 — Every path to the same invariant**  
**Related lenses 6, 9 and 10 — Identity, external filesystem behavior and test evidence**

**Invariant** — Every valid digest handed out by the store must remain protected against subsequent same-process sweeps of the same physical directory.

`_kept_locked()` identifies the directory using:

```python
key = os.path.normcase(str(config_dir.resolve()))
```

On Windows, resolving an ordinary absolute path and its extended-length spelling can produce different strings for the same physical directory.

Both `_KEPT` and `_SWEPT` consequently maintain separate state for these aliases.

**Concrete failure scenario**

1. Caller A successfully ensures digest A through `C:\data\review_run\o9_config`.
2. Ensure registers A under the ordinary resolved path.
3. Caller B invokes either sweep API through `\\?\C:\data\review_run\o9_config`, supplying a disjoint keep set.
4. `_kept_locked()` creates a second entry without A.
5. Line 216 classifies A as stale. Line 222 attempts to unlink it without checking its contents.

This requires no malicious process, directory replacement or concurrent execution.

**Reproduction evidence**

I confirmed on Windows with Python 3.14 that the ordinary and extended-length paths to the current repository satisfy `Path.samefile()` while producing distinct store keys.

I then exercised the actual store function bodies with in-memory substitutes for file operations.

| Sweep | Directory spelling | Keep-set entries | Protected digest selected for deletion |
|---|---|---:|---|
| Direct | Original | 1 | No |
| Direct | Extended | 2 | **Yes** |
| Once | Original | 1 | No |
| Once | Extended | 2 | **Yes** |

No physical file was deleted.

**Why the new regression misses this**

[test_sp4_o9_config_store.py:431–451](tests/integration/test_sp4_o9_config_store.py#L431) uses the same `cfg` spelling for every operation. It correctly establishes registration across all three successful ensure paths, but does not establish that aliases share protection.

**Severity rationale**

Production materialization consistently derives its directory from `rt.root.root` and pre-registers requested names. I found no demonstrated alias transition in that execution path. The defect remains reachable through the public store interface on the primary supported platform.

**Recommended correction**

Use a consistent directory identity for both `_KEPT` and `_SWEPT`, including equivalent Windows path representations. An inconclusive identity lookup should prevent destructive classification.

Add a Windows regression that ensures through one spelling and sweeps through the other, retaining an unrelated stale digest as a positive deletion control.

**Adjacent variants to check next round**

- Extended-length ensure followed by ordinary-path sweep.
- Ordinary and extended UNC spellings.
- Direct sweep and first once-sweep independently.
- Failed sweep followed by retry through another spelling.
- Fresh publication, verified reuse and losing publication.
- Distinct physical directories that must retain independent latch state.

## CX5-1 verification

| Requirement | Assessment |
|---|---|
| Fresh publication registers the returned digest | Closed |
| Verified reuse registers the returned digest | Closed |
| Losing publisher registers the verified winner | Closed |
| Registration occurs before releasing `_STORE_LOCK` | Closed |
| Failed ensure registers nothing | Closed |
| Direct and once-sweeps preserve registered names under the same key | Closed |
| Equivalent directory spellings preserve registered names | **Open — CX6-1** |

The new regression has a meaningful positive control. Its unrelated digest must disappear while all three requested digests survive. A trivial sweep that deletes nothing cannot satisfy the test.

## Full-range assessment

| Area | Assessment |
|---|---|
| CX1-1 through CX1-6 | Original marker, guard, deferred-prune and rollback machinery removed. No recurrence identified under the declared trust boundary. |
| CX2-1 through CX2-6 | Earlier corrections remain present, subject to the directory-identity qualification above. |
| CX3-1 through CX3-3 | PID bounds, inconclusive metadata handling and store serialization remain intact. |
| CX4-1 through CX4-2 | Public operation locking and contention/completion assertions remain intact. |
| Publication | Exclusive temporary creation, synchronization, no-overwrite hard-link publication and subsequent verification preserve the intended ordering. |
| Crash recovery | Interrupted publication leaves either temporary residue or a complete published file. |
| Windows sharing | Store operations serialize the link-to-temp-unlink window. External sharing failures remain a documented limitation. |
| PID reuse | A recycled live PID conservatively preserves temporary residue. |
| Launch integrity | No demonstrated wrong-byte launch within the declared trust boundary. |
| Sweep latch | Failed inspection and removal permit retry. Directory aliases can independently consume the latch. |
| Removed implementation | No remaining references found to the deleted stage modules, DACL module, former PID helper or removed Win32 helpers in `src`, `tests` or `scripts`. |
| Removed tests | Confirmed 45 removed test definitions. The mixed-purpose deadline receipt coverage has been restored. |
| Source-size constraint | Every Python file under `src/` satisfies the 600-line limit. |

### Changed source line counts

| File | Lines |
|---|---:|
| `_o9_config_store.py` | 232 |
| `_profile_config_checks.py` | 597 |
| `_receipt_verify.py` | 439 |
| `_scratch_win32.py` | 61 |
| `_o9_scratch_win32.py` | 441 |
| `host_probe.py` | 346 |
| `_daemon_handoff_factory.py` | 594 |

## Verification boundary

This was a read-only review. I inspected both Git ranges, prior findings, the design amendment, implementation plan, fix note, implementation and regression changes.

The Graphify launcher failed to canonicalize its script path, and its elevated query request was rejected by the approval mechanism. I continued through direct source inspection. Git status showed a modified Graphify query-stamp file, which I left untouched.

I did not execute pytest, native hard-link sharing experiments, POSIX integration tests or architecture gates. The Windows alias behavior was verified against the real filesystem, with deletion decisions reproduced in memory. No source, test or documentation files were edited.

The remaining issue is narrowly scoped. Resolve CX6-1 and establish cross-alias protection before resealing.

VERDICT: CHANGES REQUESTED