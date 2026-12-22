# Round 5 independent review

**Verdict — Request changes.** 0 P1, 1 P2, 1 P3.

Reviewed `70096f01..38d9fb44`, including the Round 5 diff, previous four reviews, fix note and all four changed Python files. Applied all 11 review lenses.

**I accept the narrowed guarantee.** One level-0 run per checkout, including its cooperating shards, is a reasonable boundary. Excluding pre-existing semantically divergent caches is also acceptable because the product integrity guard remains intact.

One startup-order variant remains inside that boundary.

## P2 — Significant

### R5-F1. An early probe snapshot can already be invalid when the helper returns successfully

**Location:** [pyc_precompile.py:119–122](tests/support/pyc_precompile.py#L119), [conftest.py:13–16](tests/conftest.py#L13), [fix note:43–45](docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md#L43)

**Invariant:** Preparation must establish that any existing same-tree probe snapshot remains valid before allowing normal test execution.

**Lenses:** 4 — Every path, 5 — Concurrency and cutoffs, 7 — Fail closed.

The early-import guard is conditional on `stale` being nonempty.

```python
if stale and isinstance(probe_file, str) and not voids_live_probe_snapshot:
```

That checks whether the helper would invalidate the snapshot. It misses invalidation that has already happened.

**Concrete failure scenario**

1. A level-0 checkout has fresh caches except for `cli/main.py`.
2. An explicit pytest plugin imports `scripts.probe_o9_hosts` before conftest discovery.
3. The probe records `main.cpython-314.pyc` as `__ABSENT__`.
4. The plugin subsequently imports `superbrain.cli.main`, creating that final missing cache.
5. Conftest runs the helper. Every cache is now fresh, so `stale` is empty.
6. Preparation succeeds. A subsequent probe check rejects the newly appeared cache.

This requires one pytest invocation, one interpreter, optimization level 0 and no source edits.

I reproduced the relevant state transition using the actual helper and probe under CPython 3.14.7, with filesystem operations simulated in memory to preserve read-only review.

| Check | Observed |
|---|---|
| CLI module initially unloaded | True |
| Newly populated cache passes `is_fresh` | True |
| Preparation returns successfully | True |
| Probe subsequently rejects cache | `unexpected bytecode cache appeared post-import: main.cpython-314.pyc` |

This is a partial reopening of R1-F5 and R2-F5. The product still fails closed. The defect concerns test-session readiness and the claimed early-import refusal.

**Recommendation:** Simplify the startup contract. Reject an already-loaded same-tree probe on initial preparation unless the caller explicitly owns snapshot recapture. Alternatively, validate the existing snapshot before accepting it. Account for repeated legitimate preparation calls.

**Adjacent variants:** Plugin auto-discovery, an early plugin that repairs the last stale cache, programmatic `pytest.main()`, cached `pyc_ready` imports, redirected caches and early ordinary imports by a cooperating process.

## P3 — Documentation consistency

### R5-F2. The helper still promises stronger validation than the accepted guarantee

**Location:** [pyc_precompile.py:54–57](tests/support/pyc_precompile.py#L54), [fix note:29–35](docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md#L29), [fix note:72–77](docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md#L72)

**Invariant:** Every description of cache readiness must use the same acceptance boundary.

**Lens:** 11 — The document agrees with itself.

The new guarantee-boundary paragraph correctly excludes pre-existing semantically divergent caches. However, `is_fresh` still states that both the importer and probe accept the cache as is.

The fix note also says level-1/2 caches stay absent, then correctly describes repairing existing optimized caches.

**Concrete failure scenario:** A maintainer relies on the helper's docstring to establish full probe readiness for restored caches compiled with `-X no_debug_ranges`. The helper accepts them, while the product's source comparison rejects them, as established in Round 4.

**Recommendation:** Describe `is_fresh` as establishing conservative importer readiness and structural payload validity. Qualify the optimized-cache absence statement to apply to initially absent caches.

**Adjacent variants:** Foreign code objects, same-second same-size replacements, restored optimized caches and different compilation settings.

## Previous finding disposition

| Finding | Status | Assessment |
|---|---|---|
| R1-F1 | Closed within scope | Local and redirected level-0 targets covered. |
| R1-F2 | Closed within scope | Timestamp, size, body and conservative rewrite checks. |
| R1-F3 | Closed | Independent inventory and specific positive pins. |
| R1-F4 | Closed | Shared lock and bounded acquisition. |
| R1-F5 | **Partial** | Early-import variant remains in R5-F1. |
| R1-F6 | Closed as documentation | Full-partition acceptance remains outstanding. |
| R2-F1 | Closed by scope | Independent optimized sessions excluded. |
| R2-F2 | Closed for importer readiness | Conservative acceptance is appropriate. |
| R2-F3 | Closed | Independent, nonempty target inventory. |
| R2-F4 | Closed | Explicit preconditions and unconditional probe execution. |
| R2-F5 | **Partial** | Already-invalid snapshot can escape preparation. |
| R3-F1 | Closed by scope | Concurrency narrowing accepted. |
| R3-F2 | Closed | Missing CLI cache makes repair necessary. |
| R3-F3 | Closed | Tampering isolated to a private cache. |
| R3-F4 | Closed within scope | Existing optimized caches and trailing bytes handled. |
| R3-F5 | Closed | Recognized contention errors retried. |
| R4-F1 | Closed by scope | Semantic comparison deliberately excluded. R5-F2 concerns wording. |
| R4-F2 | Closed | Exact source and cache pins with current digests. |
| R4-F3 | Substantially closed | Concurrency and twin descriptions corrected. R5-F2 remains. |

## Specific technical assessments

### Cache coverage

For supported cooperating interpreters, `cache_targets` plus `existing_optimized_caches` cover the expected local and redirected paths.

I compared all 365 tracked sources against the actual probe path generator under CPython 3.14.7.

| Prefix configuration | Level-0 path mismatches |
|---|---:|
| Default | 0 |
| Absolute redirected prefix | 0 |
| Relative redirected prefix, unchanged working directory | 0 |

Isolated `-I` and `-E` children are covered by local targets. Arbitrary `__spec__.cached` overrides remain outside general enumeration.

No additional cache-target finding.

### Importer equivalence

**`is_fresh` is not exactly equivalent to CPython's timestamp-cache acceptance.** Its conservative differences are acceptable.

| Cache condition | Helper | CPython importer |
|---|---|---|
| Valid timestamp, flags 0 | Accept | Accept |
| Valid timestamp, flags 2 | Reject | Accept |
| Valid code followed by trailing bytes | Reject | Accept |
| Incorrect timestamp or size | Reject | Reject |
| Truncated marshal body | Reject | Loading fails |

I found no demonstrated ordinary timestamp cache accepted by the helper that subsequently causes an importer rewrite. The stronger semantic comparison remains the product's responsibility under the accepted scope.

### Lock correctness

| Check | Assessment |
|---|---|
| Windows `LK_NBLCK`, byte zero | Correct |
| POSIX nonblocking `flock` | Correct |
| Per-tree identity independent of `TEMP` | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition deadline | Approximately 120 seconds |
| Permanent non-contention errors | Propagate immediately |
| Process termination | OS releases lock |
| Compilation duration | Outside acquisition deadline |

No additional lock finding. Native contention and termination experiments were not performed this round.

### Regression twins

The Round 5 positive twin closes R4-F2.

| Mutation or precondition | Assessment |
|---|---|
| Empty source inventory | Rejected |
| Empty pin map | Rejected |
| No-op repair on the copied tree | Rejected |
| CLI module already loaded | Rejected |
| Missing CLI source pin | Rejected |
| Missing CLI cache pin | Rejected |
| Incorrect CLI pin digest | Rejected |
| Changed cache after positive import | Rejected |
| Unexpected negative exception category | Rejected |

The selected late modules remain reasonable. `copytree` preserves source timestamps through its default `copy2` behavior on ordinary filesystems. Removing both package cache directories establishes the required missing-target condition. The explicit positive freshness and digest checks provide meaningful evidence.

### Gate budget

**The 300-second partition risk remains open.**

Round 5 adds only small pin-map lookups and digest operations to the positive twin. I found no material new timing risk specifically attributable to this round.

The cumulative change still introduces:

- Serialized cache inventory and unmarshalling during startup.
- Potential repeated scans through conftest and `pyc_ready`.
- A copied-tree subprocess regression test.
- Up to 120 seconds of lock acquisition waiting.

The reported standalone host-profile runs of 126 and 164 seconds cannot establish full-partition acceptance. Fresh partition receipts remain necessary.

## Verification performed

| Check | Result |
|---|---|
| Branch and HEAD identity | Confirmed `sp4_review_promotion`, `38d9fb44` |
| Whole change and Round 5 diff | Reviewed |
| Eleven review lenses | Applied |
| Product probe unchanged | Confirmed |
| Early-snapshot state experiment | R5-F1 reproduced in memory |
| Level-0 path comparison | 365 sources, zero mismatches |
| Ruff, four changed Python files | **PASS** |
| Mypy, Windows target | **PASS** |
| Mypy, Linux target | **PASS** |
| Mypy, macOS target | **PASS** |
| `git diff --check` | **FAIL** — trailing whitespace in the archived R4 review, line 3 |
| Python 3.11 runtime | Unverified |
| Native Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. Graphify's launcher failed, so I used its existing graph JSON for scoped navigation. I excluded the archived review's Markdown trailing whitespace from severity ranking.

**Acceptance recommendation:** Retain the narrowed guarantee. Resolve R5-F1 through a simpler startup contract, synchronize the remaining wording, and obtain fresh partition evidence before accepting `38d9fb44` as the remediation candidate.