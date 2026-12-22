# Round 6 independent review

**Verdict — Request changes.** 0 P1, 1 P2, 0 P3.

Reviewed `70096f01..c89fcaeb`, including the latest commit, the five previous reviews, the fix note and all four changed Python files. Applied all 11 review lenses.

**I accept the narrowed guarantee.** One level-0 run per checkout, including cooperating shards, is a reasonable boundary. Excluding semantic equivalence of restored caches is also acceptable because the product integrity guard remains intact.

Both R5 findings are closed. One adjacent cache-path variant remains.

## P2 — Significant

### R6-F1. Relative cache prefixes lose their identity when the working directory changes

**Locations**

- [pyc_precompile.py:36–40](tests/support/pyc_precompile.py#L36)
- [test_sp4_review_host_profile.py:13016–13020](tests/integration/test_sp4_review_host_profile.py#L13016)
- [probe_o9_hosts.py:2563–2574](scripts/probe_o9_hosts.py#L2563)

**Invariant** — A cache path recorded by the snapshot must continue to identify the same physical cache throughout the supported test session.

**Lenses** — 4, Every path to the same invariant. 9, The world outside the daemon. 10, Evidence and oracles.

`cache_targets()` preserves the relative path returned by `cache_from_source()` when `PYTHONPYCACHEPREFIX` is relative. The probe records both that relative path and its resolved equivalent.

The relative key remains sensitive to subsequent working-directory changes.

**Concrete failure scenario**

1. Launch level-0 pytest with `PYTHONPYCACHEPREFIX=relative`.
2. Preparation creates the redirected caches relative to the checkout.
3. The probe snapshots those caches as present.
4. `test_s2_r16_m7_m8_m10_rollback_error_pre_neutralize_and_json_digits` changes the working directory to `rel_ws`.
5. The test forces `sys.platform` to `win32` and calls `probe_o9_hosts.main()`.
6. `_collect_loaded_code_pin_items()` checks the relative cache candidate against the original snapshot.
7. The same relative key now resolves beneath `rel_ws`. The probe reports `pre-import bytecode cache vanished`.

No concurrent independent session, optimization change or source edit is required.

I reproduced the path-resolution failure using the actual helper and extracted probe functions under CPython 3.14.7, with a simulated present-cache snapshot and no filesystem writes.

```text
pre-import bytecode cache vanished: probe_o9_hosts.cpython-314.pyc
```

The original cache need not have changed or disappeared.

**Recommendation**

Normalize a configured relative cache prefix to an absolute path before tracked imports and snapshot capture, accounting for already-loaded modules and subprocess inheritance. Alternatively, explicitly reject relative prefixes at the supported startup boundary.

Add a regression exercising a working-directory change followed by the real pin-collection path.

**Adjacent variants to check next round**

- Relative prefixes containing `..`.
- Startup from a nested working directory.
- Modules already carrying relative `__spec__.cached` values.
- Subprocesses launched with a different `cwd`.
- Redirected, local and existing optimized caches.
- Both working-directory-changing host-profile tests.
- Absolute prefixes as the positive twin.

## Previous finding disposition

| Finding | Status | Assessment |
|---|---|---|
| R1-F1 | **Partial** | Isolated children covered. Relative-prefix variant remains in R6-F1. |
| R1-F2 | Closed | Timestamp, size, body and conservative rewrite checks. |
| R1-F3 | Closed | Independent inventory and digest checks. |
| R1-F4 | Closed | Per-tree lock with bounded acquisition. |
| R1-F5 | Closed | Conftest-independent preparation and unconditional early-import refusal. |
| R1-F6 | Closed as documentation | Full-partition acceptance remains outstanding. |
| R2-F1 | Closed by scope | Independent optimized runs excluded. |
| R2-F2 | Closed | Conservative importer readiness is appropriate. |
| R2-F3 | Closed | Independent, nonempty inventory. |
| R2-F4 | Closed | Explicit preconditions and unconditional child checks. |
| R2-F5 | Closed | Already-loaded same-tree probe refused. |
| R3-F1 | Closed by scope | Concurrency narrowing accepted. |
| R3-F2 | Closed | Missing CLI cache makes repair necessary. |
| R3-F3 | Closed | Tampering isolated to a private copy. |
| R3-F4 | Closed within scope | Existing optimized caches and complete payload consumption covered. |
| R3-F5 | Closed | Permanent non-contention errors propagate. |
| R4-F1 | Closed by scope | Semantic equivalence explicitly excluded. |
| R4-F2 | Closed | Exact source and bytecode pins verified. |
| R4-F3 | Closed | Scope and twin descriptions synchronized. |
| R5-F1 | Closed | Refusal occurs before lock acquisition, regardless of freshness. |
| R5-F2 | Closed | Validation and optimized-cache wording corrected. |

## Specific technical assessments

### Cache coverage

I compared the helper against the actual probe path generator across all 365 tracked sources.

| Configuration | Level-0 path mismatches |
|---|---:|
| Default | 0 |
| Absolute redirected prefix | 0 |
| Relative prefix, unchanged working directory | 0 |
| Relative prefix, changed working directory | **Physical identity failure** |

Local targets cover `-I` and `-E` children. Existing optimization-level caches are handled separately. Arbitrary `__spec__.cached` overrides remain outside general enumeration.

### Importer equivalence

**`is_fresh()` is deliberately stricter than CPython's importer.** That is acceptable under the documented guarantee.

| Cache condition | Helper | CPython importer |
|---|---|---|
| Valid timestamp, flags 0 | Accept | Accept |
| Valid timestamp, flags 2 | Reject | Accept |
| Valid code with trailing bytes | Reject | Accept |
| Incorrect timestamp or size | Reject | Reject |
| Truncated code payload | Reject | Loading fails |

I confirmed the first three cases against CPython 3.14.7 using synthetic cache bytes.

I found no ordinary timestamp cache accepted by the helper that would subsequently cause an importer rewrite. Python 3.11 runtime equivalence remains independently unverified this round.

### Lock correctness

| Check | Assessment |
|---|---|
| Windows nonblocking byte-zero lock | Correct |
| POSIX nonblocking exclusive `flock` | Correct |
| Per-tree identity independent of `TEMP` | Correct |
| Ignored lock location | Confirmed with `git check-ignore` |
| Acquisition deadline | Approximately 120 seconds |
| Non-contention errors | Propagate immediately |
| Process termination | OS releases lock |
| Compilation duration | Outside acquisition deadline |

No additional lock finding. Native contention and termination experiments were not performed.

### Regression tests and twins

| Mutation or precondition | Assessment |
|---|---|
| Empty source inventory | Rejected |
| Empty pin map | Rejected |
| No-op repair | Rejected |
| CLI already loaded | Rejected |
| Missing CLI source or cache pin | Rejected |
| Incorrect pin digest | Rejected |
| Changed positive cache | Rejected |
| Wrong negative exception category | Rejected |
| Already-loaded probe with fresh caches | Rejected |
| Relative prefix followed by `chdir` | **Missing coverage** |

The selected late modules remain reasonable. The copied-tree test preserves source timestamps through `copytree`'s default `copy2` behavior on ordinary filesystems. Its explicit absence, freshness, unchanged-digest and pin assertions provide meaningful causal evidence.

The new R5 regression exercises the correct refusal condition. I independently confirmed that refusal occurs before directory creation.

### Gate budget

**The 300-second partition risk remains open.**

Round 6 adds another full freshness scan in the new refusal test. The cumulative change also includes serialized startup scans, potential duplicate preparation through conftest and `pyc_ready`, the copied-tree subprocess test and up to 120 seconds of lock waiting.

The recorded standalone host-profile results of 126 and 164 seconds do not establish full-partition acceptance. Fresh partition receipts remain necessary.

## Verification performed

| Check | Result |
|---|---|
| Branch and HEAD | `sp4_review_promotion`, `c89fcaeb` |
| Whole change and latest diff | Reviewed |
| Eleven review lenses | Applied |
| Product probe unchanged | Confirmed |
| Cache-path comparison | 365 sources |
| Relative-prefix identity failure | Reproduced in memory |
| Early-import refusal | Confirmed in memory |
| Ruff, four changed Python files | **PASS** |
| Mypy, Windows target | **PASS** |
| Mypy, Linux target | **PASS** |
| Mypy, macOS target | **PASS** |
| `git diff --check` | **PASS** |
| Python 3.11 runtime | Unverified |
| Native Linux/macOS execution | Unverified |
| Full pytest and partition gate | Unverified |

The review remained read-only. The Graphify launcher failed, so I consulted its existing graph JSON. The approval request for unrestricted interpreter access failed. I completed static checks using the accessible system interpreter and repository dependencies.

**Acceptance recommendation:** Retain the narrowed guarantee, resolve R6-F1 through stable prefix identity or explicit startup rejection, and obtain fresh full-partition evidence before accepting the remediation.