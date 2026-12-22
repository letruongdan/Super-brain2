## Independent review — Round 2

**Branch** `sp4_review_promotion`  
**Reviewed** `83398d6a..6e42c002`, prioritizing `13b075e0..6e42c002`

I found **two P2 findings and one P3 finding**. The redesign closes the original stage-directory cleanup defects, but the replacement store still has two failure paths that prevent reliable recovery and one Windows concurrency issue.

## Findings

### CX3-1 — P2 — An oversized PID escapes the Windows liveness check

**Location** `src/superbrain/adapters/os/host_probe.py:326`, `src/superbrain/adapters/harness/_o9_config_store.py:151–154`

**Lens 7 — Fail closed at limits and on the unknown**

**Invariant** — An invalid or unrepresentable writer PID must preserve the temp and allow the sweep to continue.

`_TEMP_RE` accepts arbitrarily long decimal PID strings. Python successfully converts a 40-digit PID to `int`, but Windows `ctypes` raises `ctypes.ArgumentError` when passing that integer to `OpenProcess`.

The exception handler catches `OverflowError`, `ValueError` and `OSError`. It misses `ctypes.ArgumentError`.

**Concrete failure**

1. The directory contains `.tmp-9999999999999999999999999999999999999999-ee.json`.
2. The first materialization starts the sweep.
3. `OpenProcess` argument conversion raises.
4. The exception escapes the sweep and materialization. The latch remains unset, so subsequent requests encounter the same failure.

I reproduced this on Windows Python 3.14 using the actual function bodies and mocked directory operations.

```text
<class 'ctypes.ArgumentError'> argument 3: OverflowError: int too long to convert
unlink 0
```

The regression test at `tests/integration/test_sp4_o9_config_store.py:204–215` includes this oversized PID but replaces `pid_confirmed_dead_os` with a mock. Consequently, it bypasses the failing conversion.

**Adjacent variants to check next round**

- `2**32`, `2**32 + os.getpid()` and much larger integers.
- Windows PID zero and the maximum representable DWORD.
- POSIX PID conversion overflow.
- A malformed temp alongside a genuinely dead writer and a valid current digest.
- A real-helper test that verifies the sweep completes and preserves the malformed entry.

Validate the PID range before invoking the native API. Ensure an invalid PID cannot be truncated into another process's identity.

### CX3-2 — P2 — Metadata inspection failure incorrectly consumes the sweep latch

**Location** `src/superbrain/adapters/harness/_o9_config_store.py:125–133,172–184,194–195`

**Lens 7 — Fail closed at limits and on the unknown**

**Invariant** — Inconclusive inspection of a kept digest must preserve the file and leave the sweep eligible for retry.

`_plain_regular_size()` returns `None` for several distinct outcomes.

- A confirmed nonregular file.
- A confirmed link or reparse point.
- An `os.lstat()` failure.
- An inconclusive reparse inspection.

The sweep treats all of them as successful skips. It sets `doomed = False` without updating `ok`.

The new tri-state corruption check therefore handles read failures correctly only after metadata inspection succeeds.

**Concrete failure**

1. A previous crash leaves a corrupt digest at the current settings filename.
2. A transient metadata error prevents `os.lstat()` from inspecting that file during the first sweep.
3. The sweep returns `True` and permanently sets the directory latch.
4. The metadata error clears.
5. `ensure_o9_config_file()` encounters the corrupt existing target and correctly refuses it.
6. Every subsequent materialization skips the sweep and refuses the same file until process restart.

I reproduced the incorrect sweep result with an injected `PermissionError`.

```text
metadata denied sweep True 0
```

The final value confirms that the file was preserved. The incorrect success result defeats recovery.

This conflicts with the amended design's requirement that an unreadable kept digest leave the latch unset.

**Adjacent variants to check next round**

- Failure of the first `lstat`.
- Failure during the subsequent reparse inspection.
- A file disappearing between enumeration and inspection.
- Confirmed directories and junctions, which should remain untouched without causing perpetual retries.
- A second materialization after the transient failure clears, demonstrating successful repair and reuse.

### CX3-3 — P3 — Concurrent Windows verification can prevent removal of the publisher's temp hard link

**Location** `src/superbrain/adapters/harness/_o9_config_store.py:113–122`, `src/superbrain/adapters/os/_o9_scratch_win32.py:194–202`, `tests/integration/test_sp4_o9_config_store.py:104–121`

**Lens 5 — Concurrency, shutdown and cutoffs**

**Invariant** — Successful concurrent publication should satisfy the documented no-temp-left guarantee under supported Windows sharing semantics.

The publishing thread creates a hard link and subsequently removes its temporary name. Between those operations, another thread can open the published file through the pinned reader, which uses `FILE_SHARE_READ_ONLY`.

Both filenames identify the same underlying file. A verification handle that excludes delete sharing can prevent deletion of the temporary hard link.

**Concrete failure**

| Step | Publisher A | Reader B |
|---|---|---|
| 1 | Successfully links temp to final digest. | |
| 2 | | Opens the final digest for pinned verification. |
| 3 | Attempts to unlink the temp while B holds its handle. | Keeps the handle open. |
| 4 | Ignores the failed unlink. | Completes verification successfully. |
| 5 | Returns the verified final path. | Returns the same path. |

The temp can remain for the daemon's lifetime because the new rule deliberately preserves own-PID temps.

This does not establish a wrong-byte launch or deletion of live work. It does undermine the concurrent test's unconditional `_temps(cfg) == []` assertion and can leave an additional name for sensitive settings.

I identified this interleaving by inspection. I did not run a native NTFS reproduction.

**Adjacent variants to check next round**

- Hold a pinned reader open deterministically between publication and temp unlink.
- Concurrent publication of identical payloads.
- A failed publisher unlink followed by successful verification.
- Restart and reclamation after the original writer exits.
- Windows no-overwrite rename as the publication primitive, which the approved design already permits.

## Round 1 closure assessment

| Finding | Round 2 assessment |
|---|---|
| CX2-1 — Unreadable digest deleted | **Deletion defect closed.** Metadata failure still defeats retry through CX3-2. |
| CX2-2 — Retry deletes live same-process work | **Closed within the declared single-owner boundary.** Own-PID preservation and `_KEPT` protect both temp and digest names. |
| CX2-3 — Unbounded existing-file reads | **Closed for store verification and sweep.** Windows receives `max_bytes`, and POSIX reads at most `max_bytes + 1`. |
| CX2-4 — Removed deadline coverage | **Closed.** The port restores parser and receipt-verdict assertions, including malformed Unicode and oversized suffixes. |
| CX2-5 — Machine-dependent PID 1 assumption | **Closed.** The test explicitly controls that observation. |
| CX2-6 — Unknown process state authorizes deletion | **Partially closed.** Ordinary inconclusive process queries preserve the temp. Out-of-range Windows input still escapes through CX3-1. |

## CX1 disposition

The original publication registry, deferred revoke, marker, guard and two-phase cleanup mechanisms have been removed. I found no recurrence of the original CX1-1 through CX1-5 destructive transitions within the stated trust boundary.

CX1-6's evidence concern remains relevant in the replacement tests. The oversized-PID mock demonstrates how an apparently covered negative case can bypass the actual failure.

## Additional review results

- **Launch integrity.** I found no demonstrated path that launches the host with incorrect derived bytes within the declared trust boundary.
- **Crash windows.** Exclusive creation, complete write, file synchronization, close and no-overwrite publication avoid exposing a partially written final target.
- **PID reuse.** A different live process reusing a writer PID conservatively retains the temp. Current-PID reuse also retains it.
- **Keep set.** Updating `_KEPT` before attempting the sweep correctly protects previously requested digests during later retries.
- **Removed tests.** I compared the 45 removed test definitions and their surviving API references. The restored deadline matrix addresses the identified mixed-purpose receipt coverage.
- **Deleted APIs.** No remaining references were found in `src`, `scripts` or `tests` for the removed stage modules, DACL module or `pid_is_alive_os`.
- **Probe re-snapshot.** The missing-snapshot and stale-bytecode negative checks remain. I have no separate finding against the adjustment.
- **Legacy residue.** The design explicitly accepts retention of the former `_o9_profile` directory and the documented orphan-handle fallback.

### Source line limits

| Changed surviving source file | Lines | Result |
|---|---:|---|
| `_o9_config_store.py` | 195 | PASS |
| `_profile_config_checks.py` | 597 | PASS |
| `_receipt_verify.py` | 439 | PASS |
| `_scratch_win32.py` | 61 | PASS |
| `_o9_scratch_win32.py` | 441 | PASS |
| `host_probe.py` | 342 | PASS |
| `_daemon_handoff_factory.py` | 594 | PASS |

## Verification boundary

The review was read-only. I inspected the requested diffs, design amendment, plan, fix note, prior reviews, supporting implementations and removed test definitions. I ran in-memory fault-injection probes without writing bytecode.

The required Graphify query was attempted before searching. Its launcher failed under the sandbox, and the escalation request was rejected. I continued with the supplied file locations and Git history.

I did not run pytest, native filesystem integration tests or POSIX execution. The two reproduced failures establish sufficient grounds to request changes before resealing.

VERDICT: CHANGES REQUESTED