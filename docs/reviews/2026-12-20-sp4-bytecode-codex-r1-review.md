# Independent review — `06c63dd2`

**Verdict: Request changes.** The root-cause analysis is correct for the reported clean-checkout failure, and the product guard remains unchanged. However, the fix does not establish the claimed invariant across all execution paths.

**Findings: 2 P1, 3 P2, 1 P3.**

## P1 — Blocking findings

### F1. Isolated subprocesses can still create caches after the snapshot

**Location:** `tests/conftest.py:36–37`, `tests/support/crash.py:39`, `scripts/probe_o9_hosts.py:58–73`

**Invariant:** Every cache location and optimization level that a subsequent interpreter can populate must remain consistent with the pre-import snapshot.

**Lens:** 4 — Every path to the same invariant. Also 9 — The world outside the daemon.

**Failure scenario:**

1. Run pytest on a clean checkout with `PYTHONPYCACHEPREFIX` configured.
2. Precompilation populates the redirected cache directory.
3. The probe records the corresponding local `__pycache__` entries as `__ABSENT__`.
4. An existing test launches `python -I`, which ignores `PYTHONPYCACHEPREFIX`, and imports `superbrain` from the editable checkout.
5. The child creates local caches that the probe subsequently rejects.

`tests/support/crash_child.py:17–19` provides a concrete importer. `tests/integration/test_apply_backup_mode.py:11172` provides another isolated interpreter entry point.

The equivalent failure exists with `PYTHONOPTIMIZE=1` or `2`, because `-I` ignores that environment setting and uses the default optimization level.

The fix note's conclusion that subprocesses inherit the relevant configuration is incorrect.

**Adjacent variants:** `-E`, sanitized environments, explicit `-O`/`-OO`, concurrent sessions with different optimization levels, and redirected versus local caches on all three platforms.

### F2. `compileall` does not guarantee freshness or prevent subsequent rewrites

**Location:** `tests/conftest.py:36–37`, `docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md:18–24`

**Invariant:** Precompilation must establish import-compatible caches without rewriting caches already covered by another active snapshot.

**Lens:** 4 — Every path to the same invariant. Also 5 — Concurrency and cutoffs.

There are two distinct failure paths.

- **Timestamp caches:** `compileall` checks the first 12 header bytes, omitting source size. A source changed within the same timestamp second, with a different size, can retain a stale cache. Python's importer checks the size and subsequently rewrites it.
- **Hash-based caches:** With `SOURCE_DATE_EPOCH` set, `py_compile` generates checked-hash caches. `compileall`'s timestamp-based fast path rejects those headers and recompiles them on subsequent invocations.

The lock serializes precompilers, but it does not protect an existing snapshot once the first process releases the lock. A later shard can therefore rewrite caches while an earlier shard is running. Different resulting bytes will trigger the existing digest guard.

I confirmed both fast-path behaviours with a read-only, mocked experiment against local CPython 3.14.7.

| Input | Calls to `py_compile.compile` |
|---|---:|
| Matching timestamp, incorrect source size | 0 |
| Checked-hash header | 1 |

The experiment establishes the incorrect freshness decision and repeated compilation. It does not establish that every repeated compilation produces a different digest.

**Adjacent variants:** Python 3.11 and 3.14, checked and unchecked hash caches, restored caches, same-second source changes, truncated headers, and concurrent collect/shard sessions.

## P2 — Significant findings

### F3. Regression test accepts incomplete and invalid evidence

**Location:** `tests/integration/test_sp4_review_host_profile.py:15145–15160`

**Invariant:** The regression oracle must independently establish complete snapshot coverage, freshness and unchanged cache identity.

**Lens:** 10 — Evidence and oracles.

**Failure scenario:** The test iterates the same snapshot whose completeness it is supposed to verify. An empty `_PRE_IMPORT_SHAS` produces an empty `bad` list and passes.

Additionally:

- A hash-based header bypasses freshness validation entirely.
- The current file digest is never compared with the recorded snapshot digest.
- The test does not establish that the cache existed before subsequent imports on an independently clean tree.
- Removing the precompile call can still pass on a warm developer checkout.

I executed the new test function in isolation with synthetic inputs. Both of these invalid cases passed:

| Mutation | Observed result |
|---|---|
| Empty source snapshot | PASS |
| Bogus hash header, missing bytecode body and mismatched recorded digest | PASS |

The reported clean-tree RED is consistent with the original defect. The committed oracle is insufficient to enforce that RED reliably.

**Adjacent variants:** Partial source inventories, omitted probe script, modified cache with unchanged timestamp and size, invalid magic, stale checked hashes, and a clean subprocess that performs a real late import.

### F4. Windows lock contention can abort a legitimate pytest session

**Location:** `tests/conftest.py:25–35`

**Invariant:** Legitimate concurrent startup must have a bounded waiting policy compatible with the gate's execution deadline.

**Lens:** 5 — Concurrency, shutdown and cutoffs.

**Failure scenario:** A slow Windows checkout, antivirus scanning, or repeated hash-based compilation keeps the byte-range lock occupied beyond the `LK_LOCK` retry window. Another pytest process receives an `OSError` during conftest import and aborts collection despite having substantial gate time remaining.

The underlying locking mechanics look correct:

- `a+b` permits the required file access.
- `seek(0)` selects the same byte range.
- Closing the file releases the lock.
- POSIX `flock(LOCK_EX)` provides mutual exclusion for cooperating processes using the same lock file.

The Windows retry limit and the unbounded POSIX wait remain inconsistent. Different temporary directories can also produce different locks for the same checkout.

**Adjacent variants:** Four simultaneous shards, a stalled lock holder, process termination, different `TMPDIR`/`TEMP` values, and concurrent interpreter versions.

### F5. Precompilation is conditional on pytest discovering `tests/conftest.py`

**Location:** `tests/conftest.py:42–44`, `tests/integration/test_sp4_review_host_profile.py:26`

**Invariant:** Every supported entry point that imports the probe must establish its cache prerequisites before that import.

**Lens:** 4 — Every path to the same invariant.

**Failure scenario:** On a clean checkout, running the regression test with `--confcutdir=tests/integration` excludes the parent `tests/conftest.py`. The test module imports the probe directly without precompilation.

An early plugin that imports the probe before conftest discovery produces the same ordering problem.

Normal repository invocation, ordinary single-file execution and the declared `pytest_plugins` ordering appear correct. The call at line 42 executes before pytest processes the conftest's plugin declaration.

The broader guarantee covering every pytest entry is unsupported.

**Adjacent variants:** `--noconftest`, alternate configuration roots, execution from nested directories, explicit `-p` plugins and programmatic `pytest.main()` invocations.

## P3 — Documentation and acceptance evidence

### F6. Gate cost and cross-platform closure are overstated

**Location:** `docs/reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md:37–55`, `scripts/gate.py:61–63,1560–1584,1661–1707`

**Invariant:** Performance and compatibility claims must be limited to the configurations actually verified.

**Lens:** 10 — Evidence and oracles. Also 11 — Document consistency.

**Failure scenario:** The reported 118-second host-profile run succeeds, but the full partition exceeds its deadline after collection and serialized shard startup.

The 300-second budget covers interpreter preflight through pytest completion. The note's assumption of one compilation followed only by inexpensive stat checks does not hold for hash-based caches.

There is insufficient evidence to conclude that this commit causes a default-environment timeout, but there is equally insufficient evidence to close the timing risk.

**Adjacent variants:** Cold and warm full partitions, four-shard Windows runs, `SOURCE_DATE_EPOCH`, Linux/macOS, both supported Python versions and the serial shard.

## Verification summary

| Check | Result |
|---|---|
| Commit and sealed parent identity | Confirmed |
| Original missing-cache diagnosis | Correct |
| Product probe guard | Unchanged |
| Normal pytest import ordering | Appears correct |
| Regression oracle mutation checks | Two invalid cases passed |
| CPython 3.14 cache fast-path experiment | Two defects confirmed |
| `ruff check --no-cache src tests scripts` | **PASS** |
| Strict mypy and lint-imports | Unverified |
| Python 3.11, Linux and macOS execution | Unverified |
| Full 300-second partition acceptance | Unverified |

I applied all 11 review lenses. No additional findings arose under lenses 1, 2, 3, 6, 7 or 8.

The review remained read-only. The project virtual-environment interpreter encountered a launcher permission error, so the isolated experiments used the installed CPython 3.14.7 interpreter. I did not run the cache-writing pytest suite or full gate.

**Acceptance recommendation:** Keep `70096f01` as the sealed baseline. Resolve F1–F5 and refresh the full-gate evidence before accepting `06c63dd2` as the remediation candidate.