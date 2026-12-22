# Independent review — O9 content-addressed config store

**Range:** `83398d6a..13b075e0`  
**Branch:** `sp4_review_promotion`

I found **four P2 findings and two P3 findings**. The redesign removes the original cleanup state machine, but the replacement sweep still violates the deletion invariant in two concrete scenarios.

The review was read-only. I inspected the diff, design, plan, fix note, removed tests and supporting implementations. I also ran an in-memory fault-injection probe with mocked filesystem operations. I did not run pytest or native Windows filesystem tests because the review prohibits file modifications.

## Findings

### CX2-1 — P2 — An unreadable current digest is treated as proven corruption

**Location:** `src/superbrain/adapters/harness/_o9_config_store.py:130–135,162–165`  
**Lens:** 7 — Fail closed at limits and on the unknown

**Invariant:** A kept digest may be deleted only after successfully reading its contents and establishing that they do not hash to its name.

`_content_matches_name()` returns `False` both for a genuine digest mismatch and for `BrainError` or `OSError`. The sweep interprets both outcomes as permission to unlink.

**Concrete failure**

1. A valid settings file exists under its correct digest.
2. The pinned read fails transiently, for example because of a Windows sharing violation or a transient I/O failure.
3. The competing handle closes before `os.unlink()`, or its sharing mode permits deletion.
4. The sweep deletes the valid current file.

The in-memory probe confirmed that a simulated `PermissionError` causes an unlink attempt against a kept, correctly named digest.

This is the same underlying classification defect as **CX1-4**. Failure to establish validity becomes authority to delete.

**Adjacent variants to check next round**

- Failure during physical-identity verification.
- Read failure after a successful open.
- Windows sharing violation followed by immediate handle release.
- POSIX read denial with directory unlink permission.
- A genuine digest mismatch as the positive deletion case.

The sweep needs to distinguish confirmed mismatch from inconclusive verification.

### CX2-2 — P2 — A failed sweep permits a later sweep to delete a live same-process writer's temp

**Location:** `src/superbrain/adapters/harness/_o9_config_store.py:138–143,170–175`, `src/superbrain/adapters/harness/_receipt_verify.py:352–354`  
**Lens:** 5 — Concurrency, shutdown and cutoffs

**Invariant:** Cleanup must never delete a temporary file belonging to an active writer.

The justification for treating `pid == os.getpid()` as a dead writer depends on all sweeps finishing before any ensure begins. The retry behavior introduced for IR1-2 invalidates that assumption.

**Concrete failure**

| Step | Thread A | Thread B |
|---|---|---|
| 1 | Sweep fails to remove an unrelated stale file. The latch remains unset. | |
| 2 | Continues into `ensure` and creates its temp. | |
| 3 | Writes and closes the temp, before publication. | Retries the sweep. |
| 4 | | Recognizes A's PID as its own and deletes A's temp. |
| 5 | `os.link()` fails because the source disappeared. | |

On POSIX the unlink can also succeed while A still has the file open. On Windows the interval after close and before publication is sufficient.

The single-daemon lock does not prevent this interleaving.

The existing test at `tests/integration/test_sp4_o9_config_store.py:197–202` actually requires deletion of a same-process temp without establishing that its writer has finished.

**Adjacent variants to check next round**

- Initial `listdir()` failure followed by concurrent materialization.
- Persistent unlink failure and repeated sweep attempts.
- Different settings payloads during a retry, where the second sweep can also remove the first caller's published digest.
- Interruption after closing the temp and before linking.
- Concurrent scan and worker preparation.

A simple resolution is to retain same-PID temps until process restart, or otherwise ensure that sweep retries cannot overlap materialization.

### CX2-3 — P2 — The configured size limit does not bound reads from existing files

**Location:** `src/superbrain/adapters/harness/_o9_config_store.py:55–64,130–135`, `src/superbrain/adapters/harness/_profile_config_checks.py:453–482`  
**Lens:** 7 — Fail closed at limits and on the unknown

**Invariant:** Verification and corruption detection must bound the bytes consumed from disk before allocating memory for the complete file.

The new store checks `len(expected_payload)` against the 1 MiB limit. Both existing-file verification and the sweep then call an unbounded reader.

- Windows calls `win_read_handle_bytes(handle)` without `max_bytes`.
- POSIX calls `fh.read()` without a limit.

**Concrete failure**

A restored or damaged config file retains its expected digest filename but contains several gigabytes. The first sweep reads the entire file into memory to determine whether its contents match. Subsequent ensure calls have the same exposure.

A `MemoryError` is outside the handled exceptions. The daemon can exhaust memory instead of taking the documented fallback.

This contradicts the approved design's explicit bounded-verification requirement.

**Adjacent variants to check next round**

- Exact limit and limit plus one.
- Large sparse files.
- Oversized kept digest during sweep.
- Oversized target during ensure after the latch has been consumed.
- Both native handle and POSIX descriptor readers.

The limit should apply to the pinned read itself. Oversize classification must also preserve the deletion distinction identified in CX2-1.

### CX2-4 — P2 — Removing a mixed-purpose stage test also removed live receipt-verification coverage

**Location:** `tests/integration/test_sp4_review_host_profile.py:19199–19256` at `83398d6a`, deleted in this range. Surviving implementation at `src/superbrain/adapters/harness/_receipt_verify.py:65,159`.  
**Lens:** 10 — Evidence and oracles

**Invariant:** Removing obsolete lifecycle tests must preserve regression coverage for surviving receipt-verification behavior.

The deleted test `test_o9_stage_closes_1137_retry_cleanup_canonical_slots_prepub_and_deadline_parse` contained a separate regression block for Win32 deadline evidence.

That block tested both the parser and the complete receipt verdict.

| Input suffix | Expected behavior |
|---|---|
| `1`, `42` | Verified |
| Empty suffix | Unsupported |
| `0`, `000` | Unsupported |
| Superscript digit | Rejected safely |
| Arabic-Indic digit | Rejected safely |
| 5,000 ASCII digits | Rejected without leaking `ValueError` |

The surviving tests contain some related deadline cases, including `n0`, but I found no equivalent coverage for the complete removed matrix.

**Concrete failure**

A future change replaces bounded ASCII validation with `suffix.isdigit()` followed by `int(suffix)`. The removed superscript and oversized-number cases would catch the resulting exception. The replacement config-store tests do not exercise this behavior.

The fix note's observation that every removed test called a stage API is insufficient to establish that every assertion concerned the deleted machinery.

**Adjacent variants to check next round**

- Extract the original deadline block into a standalone receipt regression test.
- Preserve the positive receipt verdict and negative `UNSUPPORTED` / `probe_failed` assertions.
- Check other mixed-purpose deleted tests for assertions involving surviving APIs.
- Verify that the malformed-input cases execute independently of Windows stage setup.

### CX2-5 — P3 — The sweep test assumes PID 1 is dead

**Location:** `tests/integration/test_sp4_o9_config_store.py:146–154`  
**Lens:** 10 — Evidence and oracles

**Invariant:** A deterministic cleanup test must control the process-liveness observation on which its expected deletion depends.

`test_sweep_rules` creates `.tmp-1-abc.json` and expects it to be removed.

On ordinary POSIX systems PID 1 is alive. `pid_is_alive_os(1)` returns `True` on success or `PermissionError`. Consequently, the implementation correctly preserves that file and the test's exact-directory assertion fails.

**Concrete failure**

Running the new test on a conventional Linux host leaves `.tmp-1-abc.json` in the directory, producing an unexpected extra entry.

**Adjacent variants to check next round**

- Explicitly mocked live and dead PIDs.
- A reused PID belonging to a different live process.
- Permission-denied process inspection.
- Current-process and PID-namespace cases.

Use a controlled liveness result rather than a machine-dependent PID.

### CX2-6 — P3 — Unknown process state can authorize temp deletion

**Location:** `src/superbrain/adapters/harness/_o9_config_store.py:138–143`, `src/superbrain/adapters/os/host_probe.py:321–343`  
**Lens:** 7 — Fail closed at limits and on the unknown

**Invariant:** A temp is eligible for dead-writer cleanup only when the writer's absence has been established.

The fix note says unknown liveness retains the temp. The underlying helper does not consistently provide that guarantee.

- Windows `OpenProcess` failures other than access denied return `False`.
- A failed `GetExitCodeProcess` returns `False`.
- POSIX `OSError` other than `PermissionError` returns `False`.

Those failures are converted to a Boolean before `_temp_writer_gone()` can handle them.

**Concrete failure**

A Windows process-inspection failure caused by resource exhaustion returns `False` for a live PID. The sweep consequently attempts to unlink that writer's temp. The single-owner deployment reduces exposure, but the explicit dead-writer classification remains incorrect.

PID reuse itself is conservative for another live PID because the file is retained. The special handling of the current PID is the separate race in CX2-2.

**Adjacent variants to check next round**

- Failed `GetExitCodeProcess` after successful `OpenProcess`.
- Invalid PID versus transient process-query failure.
- PID zero and out-of-range numeric names.
- Access denial and reused live PID.

## CX1 disposition

| Previous finding | Assessment |
|---|---|
| CX1-1 — Lost publication identity | Closed by removal of publication records and revoke. |
| CX1-2 — Replacement child deletion | Original mechanism removed. Live-writer deletion remains possible through CX2-2. |
| CX1-3 — Orphan publication markers | Closed by removal. |
| CX1-4 — Deletion after transient classification | **Reappears in CX2-1 and CX2-6.** |
| CX1-5 — Persistent foreign guards | Closed by removal. |
| CX1-6 — Weak preservation oracles | Original deferred-state machinery removed. Replacement coverage has gaps in CX2-2, CX2-4 and CX2-5. |

## Other review results

- **Publication:** Exclusive temp creation, complete write, file `fsync`, close and no-overwrite hard-link publication form a sound normal publication sequence within the stated trust boundary.
- **Crash windows:** A crash before publication leaves a temp. A crash after successful publication can leave two names for the same complete file. Neither inherently exposes partially written target bytes.
- **Windows sharing:** The pinned reader excludes writers and deleters. A transient sharing failure must retain its inconclusive status through the sweep.
- **Launch integrity:** I found no demonstrated wrong-byte launch path within the declared same-user trust boundary. The materialization checks and existing launch-time profile binding remain in place.
- **Deleted APIs:** I found no remaining references in `src`, `scripts` or `tests` to the removed stage modules or deleted Win32 helper names checked.
- **Probe re-snapshot:** The explicit missing-snapshot and stale-bytecode negative checks remain. I have no separate blocking finding against that adjustment.
- **Logging:** The implementation follows the plan's explicit no-logging decision, although the approved design still describes static mismatch and sweep logging. The documents should record that deviation consistently.
- **Verification evidence:** The fix note's Windows results do not establish POSIX compatibility. CX2-5 gives a concrete reason to require that additional verification.

### Source line limits

| Changed surviving source file | Lines | Result |
|---|---:|---|
| `_o9_config_store.py` | 175 | PASS |
| `_receipt_verify.py` | 439 | PASS |
| `_scratch_win32.py` | 61 | PASS |
| `_o9_scratch_win32.py` | 441 | PASS |
| `_daemon_handoff_factory.py` | 594 | PASS |

The redesign is substantially simpler than the previous cleanup architecture. I would retain it and correct the classification, retry synchronization, bounded-read and regression-coverage defects before approving or resealing.

VERDICT: CHANGES REQUESTED