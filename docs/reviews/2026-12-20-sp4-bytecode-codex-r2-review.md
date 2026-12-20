# Independent review — Round 2

**Verdict: Request changes.** Reviewed `70096f01..4c55951d`, including the R1 report, remediation note and all four changed Python files. Applied all 11 review lenses.

**Findings: 1 P1, 3 P2, 1 P3.**

The original clean-checkout remediation is substantially improved. The remaining blockers concern optimization-level coverage, importer equivalence and regression-test reliability.

## R1 disposition

| Finding | Status | Assessment |
|---|---|---|
| F1 | **Partially closed** | Isolated children covered. Concurrent sessions with different optimization levels remain exposed. |
| F2 | **Partially closed** | Size checking and forced timestamp compilation fixed. Importer equivalence remains incomplete. |
| F3 | **Partially closed** | Source inventory and digest checks improved. Two observable oracle defects remain. |
| F4 | **Closed** | Shared checkout lock and bounded acquisition on both platforms. |
| F5 | **Partially closed** | Conftest-independent module import fixed. Earlier plugin imports remain possible. |
| F6 | **Closed as documentation** | Claims appropriately narrowed. Full-partition acceptance remains outstanding. |

## P1 — Blocking

### R2-F1. Concurrent optimization levels can invalidate an active snapshot

**Location:** `tests/support/pyc_precompile.py:31–36`, `scripts/probe_o9_hosts.py:58–73`

**Invariant:** Every cache path that a cooperating interpreter can populate after the snapshot must already be stable when that snapshot is captured.

**Lenses:** 4 — Every path to the same invariant. 5 — Concurrency. 9 — External processes.

**Failure scenario:**

1. Session A starts with optimization level 0 on a clean checkout.
2. Its helper creates level-0 caches and releases the lock.
3. The probe records level-1 and level-2 caches as `__ABSENT__`.
4. Session B starts on the same checkout with `PYTHONOPTIMIZE=1`.
5. Its helper acquires the same lock and creates level-1 caches.
6. Session A subsequently rejects those caches as unexpected.

The lock serializes compilation without protecting the lifetime of an existing snapshot.

I confirmed the target mismatch using the actual helper and extracted probe function under CPython 3.14.

| Configuration | Probe paths per source | Helper targets | Missing |
|---|---:|---:|---:|
| Default optimization, local | 3 | 1 | 2 |
| Default optimization, redirected | 6 | 2 | 4 |

The fix note's assertion that a second session finds every target fresh is therefore incorrect for heterogeneous optimization levels.

**Adjacent variants:** Concurrent `-O` and `-OO`, optimized parent with isolated children, stale preexisting optimized caches, shared redirected prefixes and `__spec__.cached` paths outside the expected inventory.

**Recommendation:** Establish stable coverage for all supported optimization levels, then measure the additional gate cost.

## P2 — Significant

### R2-F2. `is_fresh` is not equivalent to importer acceptance

**Location:** `tests/support/pyc_precompile.py:40–53`

**Invariant:** A cache classified as importer-ready must satisfy the importer's actual acceptance requirements.

**Lenses:** 3 — Version compatibility. 7 — Malformed inputs. 10 — Evidence.

The helper correctly checks magic, timestamp and source size. Two discrepancies remain.

I reproduced these results against CPython 3.14 using synthetic cache bytes without filesystem writes.

| Cache | `is_fresh` | CPython importer |
|---|---|---|
| Valid timestamp cache, flags 0 | True | Accepted |
| Valid header, missing bytecode body | True | `EOFError` |
| Valid timestamp payload, flags 2 | False | Accepted |

CPython accepts the lower two flag bits and determines hash-based mode from bit 0. The timestamp path subsequently unmarshals the bytecode payload. The [CPython 3.11 importer implementation](https://github.com/python/cpython/blob/3.11/Lib/importlib/_bootstrap_external.py#L622-L687) has the same relevant behavior.

**Failure scenario:** A restored cache contains a complete matching header but a truncated body. Precompilation skips it. A later import fails while loading the bytecode. The new inventory test can also accept that cache when its recorded digest matches.

The truncated-body case causes an import failure, rather than an automatic rewrite. The distinction matters when assessing the stated invariant.

**Adjacent variants:** Invalid marshal payloads, non-code objects, truncated bodies, flags 2, same-second same-size source replacements and restored optimized caches.

### R2-F3. The inventory oracle passes with an empty cache-target inventory

**Location:** `tests/integration/test_sp4_review_host_profile.py:15143–15157`

**Invariant:** The regression oracle must independently establish the completeness of the cache paths under test.

**Lens:** 10 — Evidence and oracles.

The test uses the same `cache_targets` function as the implementation.

I executed the test with a complete source inventory, an empty cache snapshot and a mutated `cache_targets` returning `[]`.

**Observed result: PASS.**

The source-count assertion succeeds, the inner loop executes zero times and `bad` remains empty.

A less extreme mutation that omits only optimized or redirected paths also escapes this oracle. Likewise, sharing `is_fresh` prevents the test from independently detecting its acceptance defects.

**Adjacent variants:** Missing local targets, missing redirected targets, omitted optimization levels, header-only caches, incorrect freshness implementations and warm-tree execution with precompilation disabled.

**Recommendation:** Derive the expected path inventory independently and assert explicit coverage before checking individual digests.

### R2-F4. Optimized child interpreters remove the actual probe check

**Location:** `tests/integration/test_sp4_review_host_profile.py:15180–15189,15192–15205`

**Invariant:** Both regression twins must execute their preconditions and the behavior being verified under every supported interpreter configuration.

**Lenses:** 4 — Entry paths. 10 — Evidence and oracles.

The child inherits `PYTHONOPTIMIZE`. Its critical operation occurs inside an assertion:

```python
assert p._collect_loaded_code_pin_items(repo)
```

CPython removes the entire expression under optimization.

I compiled the actual embedded child source at each optimization level and inspected the resulting function.

| Optimization | Late-module precondition retained | Probe call retained |
|---|---|---|
| 0 | Yes | Yes |
| 1 | No | No |
| 2 | No | No |

**Failure scenario:** With `PYTHONOPTIMIZE=1`, the negative child prints `NEG OK`. The parent fails because the expected exception never occurred. The probe was never invoked.

There is a second weakness in the positive twin. Removing the entire `composition/__pycache__` directory and importing one module does not establish that every composition cache exists before the second snapshot. The positive result depends on the subsequent import's dependency set.

`copytree` uses `copy2` by default, so retaining source mtimes is reasonable on ordinary filesystems. The test does not independently verify that those copied caches remain fresh.

**Adjacent variants:** `PYTHONOPTIMIZE=2`, filesystem timestamp precision, late-import dependency changes, previously imported modules, empty pin maps and an exception caused by an unrelated missing cache.

**Recommendation:** Execute the probe unconditionally, use explicit precondition failures, and establish the positive twin's cache state independently.

## P3 — Scope and documentation

### R2-F5. The entry-point guarantee remains broader than the implementation

**Location:** `tests/conftest.py:13–16`, `tests/support/pyc_ready.py:3–5`, `docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md:28–30`

**Invariant:** Every claimed supported startup sequence must establish cache readiness before the first probe import.

**Lenses:** 4 — Every entry point. 11 — Documentation consistency.

The new `pyc_ready` import correctly handles ordinary module collection without the root conftest.

**Failure scenario:** An explicitly loaded pytest plugin imports `scripts.probe_o9_hosts` before conftest discovery. The probe captures missing caches. The subsequent conftest precompilation creates those caches, invalidating the earlier snapshot.

The module-level `pyc_ready` import cannot repair an already imported probe.

I found no evidence that the normal gate uses such a plugin, so this is a scope issue at P3.

**Adjacent variants:** Explicit `-p` plugins, plugin auto-discovery, programmatic `pytest.main()`, repeated pytest invocations in one interpreter and cached module imports.

## Lock and gate assessment

| Check | Assessment |
|---|---|
| Windows byte-range locking | Correct acquisition pattern |
| POSIX nonblocking `flock` | Correct acquisition pattern |
| Shared per-checkout lock | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition deadline | Bounded at approximately 120 seconds |
| Process termination | OS releases the lock |
| Compilation duration | Outside the acquisition deadline |
| Permanent locking errors | Retried for up to 120 seconds unnecessarily |
| Full 300-second partition | **Unverified** |

The gate risk remains material. The entire partition shares its deadline across collection, parallel shards and subsequent serial execution. The reported 130–160-second host-profile timings alone cannot establish partition acceptance.

There is also additional cost from reading entire cache files in `pyc.read_bytes()[:16]` and from validating more cache variants if R2-F1 is addressed.

## Verification summary

| Verification | Result |
|---|---|
| Whole change and round-specific diff | Reviewed |
| All 11 review lenses | Applied |
| Product probe unchanged | Confirmed |
| Cache-target mismatch | Reproduced |
| Header-only cache acceptance | Reproduced |
| Empty-target oracle mutation | Reproduced |
| Optimized child removing probe call | Reproduced |
| Ruff, four changed Python files | **PASS** |
| Mypy, four changed files, Windows target | **PASS** |
| Python 3.11 importer | Source reviewed |
| Python 3.11 runtime, Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. The Graphify launcher failed, so I used the existing graph JSON for scoped navigation. The approval request to run the launcher outside the sandbox was rejected.

**Acceptance recommendation:** Keep `70096f01` as the sealed baseline. Resolve R2-F1 through R2-F4, narrow or substantiate the entry-point guarantee, and obtain fresh full-partition evidence before accepting `4c55951d`.