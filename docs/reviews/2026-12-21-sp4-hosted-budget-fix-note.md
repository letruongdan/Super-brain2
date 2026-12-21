# SP4 hosted gate budget on all three platforms — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, PR #4. Owner decisions:
- Split `test_apply_backup_mode.py` and move Windows to nine partitions ("Ok").
- Partition Ubuntu into two workers plus an aggregate, and macOS into three ("Ok").

## Finding (hosted run [50712261905](https://github.com/letruongdan/Super-brain2/actions/runs/50712261905) at `3f7e41e0`)

Several jobs spent the 300 s budget. The worst cell per platform:
- **windows-2022:** partition 1 on 3.11, and partition 2 on both interpreters. The shard holding
  `test_apply_backup_mode.py` timed out at its roughly 248 s shard timeout, because that file alone exceeded a hosted
  shard.
- **ubuntu-latest:** the single unpartitioned job, on both interpreters.
- **macos-latest:** part 1/2 on 3.11.

The local 3B had passed with every job within budget. Hosted runners are slower for most files, but not uniformly.

## Invariant

Every hosted and local gate job must fit its 300 s budget. That requires that no single scheduled file exceeds a
shard's timeout, and that the cell count per platform gives each partition room on the slowest environment it runs on.

## Fix

1. **Split `test_apply_backup_mode.py`.** Its 78 test functions go into two time-balanced halves (109 s each, by the
   local in-gate max): 35 stay, 43 move verbatim to `test_apply_backup_mode_part2.py`.
   - The new file imports the 24 module-level helpers it needs from the original, plus the `e2e` fixture from the
     copied header.
   - All 99 definitions are byte-identical; there are 288 cases in total (119 + 169).
   - The Windows M1 portability suite list and `test_t9_ci_seal.py` name the new file.
2. **Windows: nine partitions** (`ci.yml` worker matrix, worker and aggregate `--partition` and `--partition-count`,
   and two more aggregate downloads). `test_gate_receipt.py` pins this with the owner decision.
3. **Ubuntu: two partitioned workers plus an aggregate.** These are `gate-ubuntu-worker` and `gate-ubuntu-aggregate`,
   mirroring the macOS jobs and replacing the single `gate` job. **macOS: three partitions.** The CI contract tests
   (`test_gate_receipt.py`, `test_t9_ci_seal.py`, `test_t9_ci_checkout_bytes.py`) now check the same worker/aggregate
   contract on all three platforms.
   - `main` has no branch protection or rulesets, so renamed checks break no required check.
4. **Hosted-calibrated weights**, revised after Codex CI R1-F3 so the rule reproduces every value.
   - The weight is computed per interpreter (3.11, 3.14) by summing each file's JUnit testcase times in two sources:
     - (a) the hosted windows-2022 gate workers of run 50712261905, or, for a file that wrote no hosted JUnit there
       because its shard timed out, its local sum x 1.35;
     - (b) the local 3B workers at cf4541dd.
   - Weight = ceil to 100 ms of max(`REFERENCE_CALIBRATION` ms, max over interpreters of (a), max over interpreters
     of (b)).
   - Both runs predate the split, so testcases of `test_apply_backup_mode.py` are attributed to the part2 file by moved
     function name.
   - Files without parallel cases keep their weight, and serial weights are unchanged.
   - The script below regenerates all 265 computed entries exactly.
   - The SW9-7 placement oracle pins the four weights it was derived from, so it tests the algorithm rather than the
     calibration.
   - A new in-gate floor oracle pins the 24 budget-critical weights (R1-F4).

   Split-file inputs (ms, local in-gate sums; neither file has hosted JUnit, because the shard holding the original
   file timed out in run 50712261905):

   | File | 3.11 local | 3.14 local | x 1.35 max | Reference | Weight |
   |---|---|---|---|---|---|
   | `test_apply_backup_mode.py` | 101 464 | 104 091 | 140 523 | 73 800 | 140 600 |
   | `test_apply_backup_mode_part2.py` | 95 565 | 100 612 | 135 826 | 66 300 | 135 900 |

   For comparison, the host-profile pair, which has hosted JUnit, takes (b) because its local in-gate time dominates:
   `host_profile` 186 734 (3.11) gives 186 800; `native_probe` 67 631 (3.11) gives 67 700.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Scheduling, weights and CI layout; no durable state. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No payload or schema change. Aggregation verifies the partition count each worker receipt declares, so a 7-partition receipt cannot pass a 9-partition aggregate. |
| 4. Every path to the same invariant | fixed here | Every hosted gate path was swept: Windows workers 0–8 and their aggregate, the Ubuntu workers 0–1 and their aggregate (new), and the macOS workers 0–2 and their aggregate. The Windows M1 portability job runs a suite list, not a timed gate, and it gains the new part2 file. The local 3B runs the Windows nine-partition layout. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The 300 s job budget and the per-test deadlines are unchanged. Only the placement of whole files and the number of cells change. The worst single file on Windows (`test_sp4_remed_d_m2.py`, 207 s hosted) stays below a shard timeout of about 248 s, with no further split. |
| 6. Authority, identity, scope | not applicable | No authority path. The seal and CI variable are handled separately: reseal, then the CI variable update after the 3B pass. |
| 7. Fail closed at limits | holds | The gate still refuses any job over 300 s. Under the G1 oracle every weight stays at or above its local reference; the new weights are maxima. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Hosted runner speed varies per file (host_profile: 63 s hosted vs 187 s local in-gate). Each weight takes the maximum of both environments' measurements. For files whose hosted shard timed out, the hosted term is an estimate (local x 1.35), not a measurement, so it can under-weight such a file on hosted until the next hosted run measures it. |
| 10. Evidence and oracles | fixed here | Predictions use the hosted JUnit of run 50712261905 and the local JUnit of the 3B run at cf4541dd. Windows, nine partitions: hosted worst about 279 / 272 s and local worst about 255 / 281 s (3.11 / 3.14). macOS, three partitions: about 233 / 205 s. Ubuntu, two partitions: about 263 / 270 s. All of these are predictions; the claim rests only on the fresh 3B receipts and the next hosted run. |
| 11. The document agrees with itself | fixed here | The `gate.py` comment states the recalibration rule. The f19 comment says the weights are not derived from its table alone. The CI contract tests name the owner decision of 2026-12-21. |

## Verification

- `pytest tests/architecture`: 407 passed, 4 skipped on Windows 3.14 and on 3.11 (after the R1 fixes).
- WSL Linux, on the changed test files plus the gate/CI architecture tests: 507 passed, 171 skipped on 3.14 and on
  3.11.
- Both `apply_backup_mode` files standalone on Windows:
  - 3.11: 119 passed, and 167 passed + 2 skipped.
  - 3.14: the same counts.
- `ruff check` clean. `mypy` clean on win32, linux and darwin (687 files). `lint-imports`: 2 contracts kept.
- CI layout mutations: the contract tests fail on each of these:
  - macOS back to two partitions;
  - Ubuntu missing its part-1 download;
  - after R1-F2: aggregate `needs` removed, a download pinned to Python 3.10, a worker artifact renamed, `false` added
    to the aggregate `if`, a swapped download destination, `--expected-commit` removed, and a duplicated download.
- Pending:
  - reseal;
  - local 3B with nine Windows partitions on 3.11 and 3.14;
  - push;
  - after the 3B pass, the `T9_TEST_SEAL_R19_SHA256` update;
  - the next hosted run, which decides the timing claim on all three platforms.

## Reconstruction script

```python
"""Rebuild scripts/gate.py _HEAVY_FILE_COST_MS (2026-12-21 hosted recalibration).

Usage: python calibrate.py <repo> <local-3B-evidence-dir> <hosted-artifacts-dir>
- local: <dir>/py{311,314}/workers/part-*/attempt-*/junit-shard-*.xml from the 3B run at cf4541dd
- hosted: <dir>/win{3.11,3.14}-*/**/junit-shard-*.xml from `gh run download 50712261905` (gate-worker-windows-*)
Per interpreter, sum JUnit testcase time per file (testcases of test_apply_backup_mode.py whose function was moved
are attributed to test_apply_backup_mode_part2.py by function name). For each interpreter take the hosted sum, or,
if the file has no hosted JUnit (its shard timed out), the local sum x 1.35. Weight = ceil_100(max(reference ms,
max over interpreters of that value, max over interpreters of the local sum)). Files absent from the reference
table, or with no parallel cases, keep their current weight.
"""
import ast, collections, glob, json, math, re, sys, xml.etree.ElementTree as ET

repo, local_dir, hosted_dir = sys.argv[1:4]
A = "tests/integration/test_apply_backup_mode.py"; P2 = "tests/integration/test_apply_backup_mode_part2.py"
moved = {n.name for n in ast.parse(open(f"{repo}/{P2}", encoding="utf-8").read()).body
         if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}

def sums(pattern):
    m = collections.Counter()
    for x in glob.glob(pattern, recursive=True):
        for c in ET.parse(x).iter("testcase"):
            f = "tests/" + "/".join(c.get("classname").split(".")[1:3]) + ".py"
            if f == A and c.get("name").split("[")[0] in moved:
                f = P2
            m[f] += float(c.get("time")) * 1000
    return m

src = open(f"{repo}/tests/architecture/test_sp4_remed_e_gate_f19.py", encoding="utf-8").read()
i = src.index("REFERENCE_CALIBRATION: dict"); j = src.index("\n}\n", i)
ref = eval(src[src.index("{", i):j + 2])
hosted_term, local_term = collections.Counter(), collections.Counter()
for py in ("311", "314"):
    loc = sums(f"{local_dir}/py{py}/workers/part-*/attempt-*/junit-shard-*.xml")
    host = sums(f"{hosted_dir}/win{py[0]}.{py[1:]}-*/**/junit-shard-*.xml")
    for f in set(loc) | set(host):
        hosted_term[f] = max(hosted_term[f], host[f] if host.get(f) else loc[f] * 1.35)
        local_term[f] = max(local_term[f], loc[f])
out = {f: math.ceil(max(par, hosted_term[f], local_term[f]) / 100) * 100
       for f, (par, cases, _s, _c) in ref.items() if cases}
json.dump(out, sys.stdout, indent=0, sort_keys=True)
```

## Codex CI R1 response (`docs/reviews/2026-12-21-sp4-ci-codex-r1-review.md`)

### R1-F1 (P2): Windows skips removed portable assertions

**Invariant:** Platform gating covers only assertions that need a Win32-only mechanism.

**Sibling sweep:**
- r11, r12 and r15 now gate only their probe sections, as described in the cross-OS note F2.
- r20 is Win32 end to end, and Codex confirmed it needs no change.
- The other 25 `skipif` marks in host_profile predate this change and were not widened.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All three mixed tests were split at their probe-section boundary. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The POSIX fail-closed probe behaviour stays covered by the native_probe Linux branch. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The guard uses the real OS. r15 patches `sys.platform`, and the first attempt failed on Linux for that reason. |
| 10. Evidence and oracles | fixed here | Linux 122 passed, previously 119. Windows: all pass. |
| 11. The document agrees with itself | fixed here | The cross-OS note F2 is rewritten to match. |

### R1-F2 (P2): CI contract tests accepted broken wiring

**Invariant:** Each aggregate depends on exactly its own workers and consumes exactly their artifacts, one per
partition and path, with the exact interpreter and commit binding.

**Sibling sweep:**
- The new `test_ci_worker_aggregate_wiring_is_exact_on_every_platform` covers ubuntu, windows and macOS. It checks:
  - `needs` and both `if` guards (worker and aggregate);
  - the partition and Python matrices;
  - the worker gate arguments and the exact upload name, path and condition;
  - the aggregate downloads, exact name and path per partition and no duplicates;
  - the workers dir and `--expected-commit`.
- The older contract tests are kept.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All three platforms are checked by one parametrized test, with no per-platform special case. |
| 5. Concurrency, shutdown, cutoffs | holds | The aggregate `if: always() && <guard>` is pinned, so the aggregate still runs after a failed worker and reports it. |
| 6. Authority, identity, scope | not applicable | No authority path; the seal checks are pinned separately in test_t9_ci_seal.py. |
| 7. Fail closed at limits | fixed here | A missing, duplicated or misrouted artifact now fails the contract instead of being tolerated. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Workflow text only. |
| 10. Evidence and oracles | fixed here | Codex's four surviving mutations, plus three more (swapped destination, no `--expected-commit`, duplicate download), are each caught. |
| 11. The document agrees with itself | holds | The fix note lists the mutations. |

### R1-F3 (P2): calibration rule not reproducible for the split

**Invariant:** The documented calibration rule regenerates every committed weight from identified inputs.

**Sibling sweep:**
- The rule is restated exactly (per-interpreter sums, fallback, maximum, then a single ceiling to 100 ms) in
  `gate.py` and in this note.
- The script above regenerated the table. 88 entries moved by at most 100 ms, from the earlier
  round-to-nearest of the hosted term.
- The split-file inputs are tabulated.
- The older rule comments in `gate.py` are marked as history.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every computed entry comes from one script; the hook-deadline serial-only entry keeps its weight, as stated. |
| 5. Concurrency, shutdown, cutoffs | holds | The regenerated table changes predictions by at most 1 s; the worst predicted job is unchanged. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | G1 still passes: every weight is at least its reference. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The input locations are named: the CI run artifacts and the local evidence directory. |
| 10. Evidence and oracles | fixed here | The script and the inputs are in this note. |
| 11. The document agrees with itself | fixed here | The `gate.py` comment points here. |

### R1-F4 (P3): G1 permitted calibration regression

**Invariant:** The in-gate weights that the partition-budget prediction relies on may not silently drop to the
standalone floor.

**Sibling sweep:**
- `HOSTED_SCHEDULING_FLOOR` in f19 holds the 24 weights of at least 60 s.
- `test_budget_critical_weights_cover_the_in_gate_scheduling_floor` checks every one of them. Its self-check shows
  three things:
  - the standalone reference alone fails it;
  - G1 alone accepts that reference;
  - a deleted entry fails it.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All budget-critical files are covered. Smaller files cannot move a shard past its timeout on their own. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Lowering a critical weight now fails closed in the architecture suite. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Table data only. |
| 10. Evidence and oracles | fixed here | The self-check is part of the test, and Codex's exact mutation (73 800 ms) is the one asserted. |
| 11. The document agrees with itself | holds | G1 stays the standalone floor, as its comment says. |

### R1-F5 (P3): documentation contradicted the code

**Invariant:** Active comments and fix notes describe the current values and conditions exactly.

**Sibling sweep:**
- The G2 comments in `gate.py` and f19 are now history, and the current rule is named as the source of every weight.
- The cross-OS note gives the exact skip condition.
- The "neither environment is under-weighted" claim is qualified for estimated hosted terms.
- Other historical multipliers in `gate.py` were read; they sit under the "history" line.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every comment and note that states a weight rule or skip condition was checked. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | not applicable | Documentation only. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | The qualification names the estimate explicitly. |
| 10. Evidence and oracles | fixed here | The claims now match the code and the measurements. |
| 11. The document agrees with itself | fixed here | No active text contradicts the current values. |
