# Round 3 — Independent review

**Verdict: Request changes.** Reviewed `70096f01..35d0c53c`, including the Round 3 diff, both previous reviews, the fix note and all four changed Python files. Applied all 11 review lenses.

**Findings — 1 P1, 3 P2, 1 P3.**

The clean-checkout remediation is substantially improved. The remaining issues concern startup ordering, concurrent cache mutation, restored caches and regression-test sensitivity.

## Previous findings

| Finding | Status | Assessment |
|---|---|---|
| R1-F1 | Partial | Isolated children and redirected level-0 caches covered. Early optimized imports remain exposed. |
| R1-F2 | Partial | Size, timestamp mode and body validation improved. Restored-cache variants remain. |
| R1-F3 | Partial | Independent inventory is stronger. Positive twin remains insufficient. |
| R1-F4 | Closed | Shared checkout lock and bounded acquisition. |
| R1-F5 | Partial | Ordinary conftest-independent collection covered. Early imports remain problematic. |
| R1-F6 | Closed as documentation | Full-partition acceptance remains outstanding. |
| R2-F1 | Partial | Optimized helper invocation refused, but earlier imports can already write. |
| R2-F2 | Partial | Truncated bodies addressed. Exact importer equivalence remains false. |
| R2-F3 | Closed | Independent target inventory and importer validators address the reported mutation. |
| R2-F4 | Partial | Optimization-sensitive assertions removed. Positive twin can pass without repair. |
| R2-F5 | Partial | Canonical early probe import detected when stale targets remain. Earlier writes are irreversible. |

## P1 — Blocking

### R3-F1. Optimized startup can invalidate another session before refusal

**Location:** `tests/support/pyc_precompile.py:85–86`, `tests/conftest.py:13–16`, fix note lines 22–23 and 117.

**Invariant:** Every cooperating startup must establish its permitted cache-writing behavior before importing tracked modules.

**Lenses:** 4 — Every path, 5 — Concurrency, 9 — External behavior.

**Failure scenario**

1. Session A establishes its level-0 caches and captures an absent optimized probe cache.
2. Session B starts with `PYTHONOPTIMIZE=1` and loads an explicit pytest plugin that imports `scripts.probe_o9_hosts` before conftest discovery.
3. Python writes the probe's optimized cache before executing its module body.
4. Session B reaches `precompile_tracked_sources()` and correctly refuses optimization.
5. Session A encounters an unexpected cache appearance.

I reproduced the ordering under CPython 3.14.7 using a read-only interception of `SourceFileLoader.set_data`. The importer attempted to write `probe_o9_hosts.cpython-314.opt-1.pyc` before the helper raised its optimization error.

The refusal protects the helper's own writes. It cannot undo earlier interpreter writes.

**Adjacent variants:** `-OO`, plugin auto-discovery, early imports of `superbrain`, programmatic `pytest.main()`, redirected prefixes and simultaneous ordinary and optimized sessions.

**Recommendation:** Establish the optimization restriction at the supported process-launch boundary, or explicitly narrow the concurrency guarantee and isolate unsupported startup configurations from shared caches.

## P2 — Significant

### R3-F2. The positive twin can pass when its repair call does nothing

**Location:** `tests/integration/test_sp4_review_host_profile.py:15196–15197,15218–15221,15238–15239`.

**Invariant:** A positive regression twin must exercise the repaired behavior and fail when that repair is removed.

**Lens:** 10 — Evidence and oracles.

The test deletes only `composition/__pycache__`. Its positive import is `superbrain.cli.main`, whose cache is already copied from the parent.

I traced the actual imports under CPython 3.14.

| Stage | Newly loaded tracked modules |
|---|---|
| Negative | `composition`, `composition._doctor_sp2_eval`, `composition.doctor_probes_sp2` |
| Positive | `cli`, `cli.main` |
| New composition modules during positive import | **0** |

Both late-module preconditions held.

**Failure scenario:** Replace the child’s repair call with a no-op. The negative import has already created the composition caches it needed. The positive snapshot is recaptured, and the subsequent CLI import can use its existing copied caches. The remaining missing composition caches never need to be imported.

The independent inventory test improves overall coverage, but this twin still fails to establish causality.

**Adjacent variants:** No-op repair, partial repair, already-warm CLI caches, changed import dependencies, copied-cache timestamp precision and unrelated unexpected-cache exceptions.

**Recommendation:** Use two independent copies or subprocesses with the same deliberately missing target and the same late import. Verify the target's absence before repair, its presence and freshness before the positive snapshot, and its exact digest afterward. Check the negative exception's cache filename as well.

### R3-F3. Existing cache-tampering test races with cooperating sessions

**Location:** `tests/support/pyc_precompile.py:89–100`, `tests/integration/test_sp4_review_host_profile.py:9328–9339`.

**Invariant:** Every test that modifies a shared tracked cache must preserve concurrent sessions' snapshot integrity.

**Lenses:** 1 — Crash recovery, 4 — Sibling paths, 5 — Concurrency.

An existing test deliberately overwrites the real `review_profile` cache's magic bytes, executes `_git_build_digest`, then restores the original bytes in `finally`.

That modification occurs outside the new lock.

**Failure scenario:** Another session starts precompilation during the corruption window. It detects the invalid cache and repairs it while the first test expects corruption. Alternatively, an existing session observes the temporary change and rejects it.

A process termination during that window can also leave the shared cache corrupted.

The fix note's statement that concurrent sessions find every target fresh is therefore too broad.

**Adjacent variants:** Simultaneous host-profile runs, collection overlapping the tamper test, interrupted restoration, redirected caches and Windows sharing violations.

**Recommendation:** Move deliberate cache corruption to an isolated copy or a controlled synthetic cache candidate.

### R3-F4. Restored optimized and malformed caches remain outside the readiness guarantee

**Location:** `tests/support/pyc_precompile.py:30–34,48–57`, `scripts/probe_o9_hosts.py:2582–2621`, fix note lines 23 and 71–74.

**Invariant:** Every cache that the probe subsequently validates must either satisfy its validation requirements or be explicitly excluded from the claimed readiness guarantee.

**Lenses:** 3 — Compatibility, 4 — Every path, 7 — Malformed inputs.

Two variants remain.

- **Restored optimized caches.** The helper prepares level 0 only. The probe still enumerates and validates existing level-1 and level-2 caches. A stale `.opt-1.pyc` from an earlier run survives preparation and can fail `_git_build_digest`.
- **Trailing payload bytes.** `marshal.loads()` accepts a valid code object followed by additional bytes. The probe explicitly requires complete payload consumption using `bio.tell()`.

I reproduced the second discrepancy with synthetic cache bytes.

| Timestamp cache | `is_fresh` | CPython importer | Probe payload check |
|---|---|---|---|
| Valid, flags 0 | True | Accept | Accept |
| Valid, flags 2 | False | Accept | Accept |
| Valid code followed by junk | True | Accept | Reject |

The flags-2 discrepancy is conservative and documented. The trailing-data discrepancy contradicts the claim that the body contains exactly one code object.

**Adjacent variants:** Stale pre-existing optimized caches, incorrect magic, trailing marshal objects, same-size same-second source replacements, valid code compiled from different source and restored caches with different compilation settings.

**Recommendation:** Distinguish importer readiness from probe validity. Establish an explicit policy for existing optimized caches and verify complete marshal consumption wherever the stronger claim is made.

## P3 — Robustness

### R3-F5. Permanent lock errors consume the acquisition deadline

**Location:** `tests/support/pyc_precompile.py:60–76`.

**Invariant:** Retry only transient lock contention within the available deadline.

**Lens:** 5 — Concurrency and cutoffs.

**Failure scenario:** A filesystem rejects locking permanently. The blanket `except OSError` retries for approximately 120 seconds and eventually reports a generic lock timeout, consuming 40% of the partition budget before collection.

The same behavior applies to permanent descriptor and filesystem errors.

**Adjacent variants:** Unsupported filesystem locking, invalid descriptors, Windows access errors, POSIX `EAGAIN`/`EACCES`, interrupted calls and stalled holders.

**Recommendation:** Retry recognized contention errors and propagate permanent failures immediately.

## Lock and gate assessment

| Check | Assessment |
|---|---|
| Windows byte-range acquisition | Correct |
| POSIX nonblocking `flock` | Correct |
| Shared checkout lock | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition waiting | Approximately 120 seconds |
| Compilation duration | Outside acquisition deadline |
| Concurrent cache mutation | Exposed — R3-F3 |
| Full 300-second partition | Unverified |

The gate risk remains material. The gate assigns the host-profile file an estimated **43 seconds**, while the fix note reports standalone runs of 126 and 164 seconds. These measurements are not directly interchangeable, but the discrepancy warrants fresh partition evidence.

Every invocation now reads and unmarshals the cache inventory under the shared lock. The conftest and `pyc_ready` entry points can also perform separate scans within one session.

I found no evidence establishing a new default-environment timeout. Full-partition acceptance remains open.

## Verification

| Check | Result |
|---|---|
| Whole change and Round 3 diff | Reviewed |
| All 11 review lenses | Applied |
| Product probe unchanged | Confirmed |
| Optimized early write attempt | Reproduced |
| Positive late-import dependency trace | Reproduced |
| Flags-2 and trailing-payload behavior | Reproduced |
| Ruff, four changed files | **PASS** |
| Mypy, Windows target | **PASS** |
| Mypy, Linux target | **PASS** |
| Mypy, macOS target | **PASS** |
| `git diff --check` | **PASS** |
| Python 3.11 runtime | Unverified |
| Native Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. Graphify's launcher failed, so I used its existing graph JSON for scoped navigation. Runtime experiments used installed CPython 3.14.7.

**Acceptance recommendation:** Keep `70096f01` as the sealed baseline. Resolve R3-F1 through R3-F4, address the lock error classification, and obtain fresh full-partition evidence before accepting `35d0c53c`. Given three successive rounds of cache-coverage findings, favor isolating test-owned cache mutations and enforcing startup scope over additional per-case guards.