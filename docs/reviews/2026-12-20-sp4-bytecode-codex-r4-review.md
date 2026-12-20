# Round 4 independent review

**Verdict: Request changes.**  
Reviewed `70096f01..c30738f9`, including the Round 4 diff, all three previous reviews and the fix note. Applied all 11 review lenses.

**Findings — 0 P1, 1 P2, 2 P3.**

The original clean-checkout defect appears addressed. I accept the narrowed concurrency guarantee. One restored-cache variant remains unresolved, and two smaller issues concern evidence and documentation.

## P2 — Significant

### R4-F1. Importer-valid caches can still fail the probe's source comparison

**Location:** `tests/support/pyc_precompile.py:54–76`, `tests/integration/test_sp4_review_host_profile.py:15181–15190`, `scripts/probe_o9_hosts.py:2614–2621`

**Invariant:** Every cache claimed to be probe-ready must satisfy the probe's complete validation requirements.

**Lenses:** 3 — Version compatibility, 4 — Every path, 10 — Evidence.

`is_fresh` validates the timestamp header and complete consumption of one code object. The probe additionally compares the normalized cached code object with freshly compiled source, including `co_linetable`.

I reproduced the discrepancy using the actual probe source and CPython 3.14.7, entirely in memory.

| Cache | `is_fresh` | Importer | Probe code comparison |
|---|---|---|---|
| Normal timestamp | True | Accept | Match |
| Flags 2 | False | Accept | Match |
| Trailing bytes | False | Accept | Match¹ |
| Compiled with `-X no_debug_ranges` | **True** | **Accept** | **Mismatch** |

¹ The probe separately rejects trailing bytes before reaching the code comparison.

**Concrete failure scenario**

1. A previous, completed invocation creates caches with `-X no_debug_ranges` or `PYTHONNODEBUGRANGES`.
2. An ordinary level-0 pytest invocation starts on the same unchanged checkout.
3. Precompilation accepts those caches.
4. The new inventory test accepts them.
5. `_git_build_digest` rejects a loaded cache with `bytecode object diverges from source`.

This requires neither concurrent runs nor mid-run source edits. It falls within the narrowed scope.

The same problem applies to a restored cache containing valid code compiled from different source with matching timestamp and size.

**Recommendation:** Distinguish snapshot stability from full probe readiness. Either establish compatibility with the probe's code comparison or explicitly exclude preexisting semantically divergent caches from the readiness guarantee. Preserve the product integrity check.

**Adjacent variants:** Restored optimized caches, same-second same-size replacements, different debug-range settings, valid foreign code objects, Python 3.11 versus 3.14.

## P3 — Robustness and evidence

### R4-F2. The positive twin does not establish that the late cache was pinned

**Location:** `tests/integration/test_sp4_review_host_profile.py:15228–15242,15264`

**Invariant:** A positive twin must establish that the specific repaired resource participates in the behavior being verified.

**Lens:** 10 — Evidence and oracles.

The repair is now causal. Removing the helper leaves `main_pyc` absent, which correctly fails the test.

However, the positive check still accepts any nonempty pin map.

**Concrete failure scenario:** A regression causes `_collect_loaded_code_pin_items` to omit `superbrain.cli.main` while continuing to pin the probe and previously loaded modules. The negative composition check still raises. The positive check returns `OK`, and the separate unchanged-digest comparison succeeds.

A selective omission therefore survives the twin.

**Recommendation:** Require the positive pin map to contain `main_pyc.resolve()` with its expected digest, and preferably the corresponding source path.

**Adjacent variants:** Probe-only pin maps, omission of the CLI package, omission of only the bytecode entry, incorrect pin digest and imports resolved outside the copied checkout.

### R4-F3. The sibling sweep retains the previous concurrency guarantee

**Location:** `docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md:19–24,60,76–77,85–86`

**Invariant:** Every acceptance and coverage statement must describe the same supported execution scope.

**Lens:** 11 — Documentation consistency.

The opening scope correctly excludes concurrent independent runs on one checkout. The sibling sweep still includes another pytest session and states that concurrent sessions serialize and the second writes nothing.

**Concrete failure scenario:** A reviewer relies on the sibling sweep to approve concurrent independent invocations, including the early-plugin configuration deliberately excluded by Round 4.

The twin description also mentions removing only `composition/__pycache__`, although the implementation now removes both `composition` and `cli`.

**Recommendation:** Limit the sibling sweep to cooperating shards within one run and synchronize the twin description.

**Adjacent variants:** Concurrent gate invocations, programmatic pytest reentry, early plugins and optimization-level claims throughout the note.

## Previous finding disposition

| Finding | Status | Assessment |
|---|---|---|
| R1-F1 | Closed within scope | Local and redirected level-0 targets covered. |
| R1-F2 | Partial | Header and rewrite behavior fixed. R4-F1 remains. |
| R1-F3 | Substantially closed | Independent inventory and digest checks. R4-F2 remains. |
| R1-F4 | Closed | Shared lock and bounded acquisition. |
| R1-F5 | Closed within scope | Conftest-independent preparation and early-import refusal. |
| R1-F6 | Closed as documentation | Full-partition timing remains unverified. |
| R2-F1 | Closed by scope | Independent optimized sessions excluded. |
| R2-F2 | Closed for importer readiness | Conservative flags and complete marshal consumption are appropriate. |
| R2-F3 | Closed | Independent, nonempty target inventory. |
| R2-F4 | Substantially closed | Explicit preconditions and unconditional probe execution. |
| R2-F5 | Closed within scope | Early canonical probe import fails closed when writes are required. |
| R3-F1 | Closed by scope | Narrowing is acceptable. |
| R3-F2 | Closed | Missing CLI cache makes repair necessary. |
| R3-F3 | Closed | Deliberate corruption moved to a private copy. |
| R3-F4 | Partial | Optimized inventory and trailing bytes fixed. Different compilation settings remain. |
| R3-F5 | Closed | Recognized contention errors are retried. |

## Specific technical assessments

### Cache coverage

For ordinary cooperating level-0 interpreters, `cache_targets` and `existing_optimized_caches` cover the probe's expected local and redirected paths, including isolated children ignoring `PYTHONPYCACHEPREFIX`.

Arbitrary `__spec__.cached` overrides are not generally enumerable. The private tampering test deliberately exercises that distinction.

### Importer equivalence

`is_fresh` is **conservative rather than exactly equivalent** to CPython timestamp-cache acceptance. Flags 2 and trailing bytes demonstrate the difference.

That direction is appropriate for preventing importer rewrites. I found no demonstrated case where an ordinary timestamp cache accepted by the helper causes the importer to rewrite it. R4-F1 concerns the probe's stronger semantic comparison.

### Lock correctness

| Check | Assessment |
|---|---|
| Windows `LK_NBLCK`, byte zero | Correct |
| POSIX nonblocking `flock` | Correct |
| Per-tree lock independent of `TEMP` | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition deadline | Approximately 120 seconds |
| Permanent non-contention errors | Propagate immediately |
| Process termination | OS releases lock |
| Compilation duration | Outside acquisition deadline |

No additional lock finding.

### Regression twins

The late-module choices are reasonable. `copytree` preserves source timestamps through its default `copy2` behavior on ordinary filesystems. The explicit absence, freshness and unchanged-digest checks significantly improve the positive twin.

The negative twin rejects an unexpected exception category and restricts the reported cache filename. The remaining weakness is R4-F2.

### Gate budget

**The 300-second partition risk remains open.**

The gate includes collection, shard startup, execution and subsequent serial tests within its shared deadline. Preparation now performs serialized cache reads, unmarshalling and optimized-path existence checks. The conftest and `pyc_ready` entry points can also repeat inventory scans.

The reported standalone times of 126 and 164 seconds do not establish partition acceptance. I found no evidence proving that Round 4 introduces a new default-environment timeout.

## Verification performed

| Check | Result |
|---|---|
| Branch and HEAD identity | Confirmed `c30738f9` |
| Whole change and Round 4 diff | Reviewed |
| Eleven review lenses | Applied |
| Product probe unchanged | Confirmed |
| CPython 3.14.7 in-memory cache experiment | R4-F1 reproduced |
| Ruff, four changed Python files | **PASS** |
| Mypy Windows target, 368 files | **PASS** |
| Mypy Linux target, 368 files | **PASS** |
| Mypy macOS target, 368 files | **PASS** |
| `git diff --check` | **PASS** |
| Python 3.11 runtime | Unverified |
| Native Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. Graphify's launcher failed, so I used its existing graph JSON for scoped navigation. I did not modify repository files or run cache-writing tests.

**Acceptance recommendation:** Accept the narrowed concurrency scope. Resolve R4-F1, strengthen the positive pin assertion, reconcile the fix note and obtain fresh full-partition evidence before final acceptance.